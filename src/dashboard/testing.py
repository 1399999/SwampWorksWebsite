import json
import logging
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import timedelta
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

from accounts.permissions import is_admin
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import connections, transaction
from django.http import JsonResponse, StreamingHttpResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .checklist import SECTIONS
from .models import TestReport
from .middleware import RUN_LOCK


def reports():
    now = timezone.now()
    data = {}
    for report in TestReport.objects.all():
        expiry = report.finished + timedelta(days=7)
        data[report.section] = {
            'finished': report.finished.isoformat(),
            'remaining': max(0, int((expiry - now).total_seconds() * 1000)),
            'results': report.results if expiry > now else {},
        }
    return data


def stop_worker(process):
    # Terminate the isolated browser alongside the worker, even during a UI check.
    if os.name == 'nt':
        try:
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                           capture_output=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            logging.getLogger(__name__).warning('Could not stop test process tree')
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if process.poll() is None:
        process.kill()
    process.wait()


def execute_checks(section, marker):
    # The parent owns the scratch directory so forced termination still cleans up.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path), DEBUG='True',
                   TEMP=root, TMP=root, TMPDIR=root)
        with tempfile.TemporaryFile(dir=root) as errors, subprocess.Popen(
            [sys.executable, '-m', 'dashboard.check_worker', section, '--progress'],
            cwd=settings.BASE_DIR, env=env, stdout=subprocess.PIPE, stderr=errors,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            start_new_session=os.name != 'nt',
        ) as process:
            # Read lines independently so cancellation also works during quiet periods.
            messages = Queue()

            def read_output():
                try:
                    for line in process.stdout:
                        messages.put(line)
                finally:
                    messages.put(None)

            reader = Thread(target=read_output, daemon=True)
            reader.start()
            deadline = time.monotonic() + 90
            try:
                final = None
                while marker.exists():
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(process.args, 90)
                    try:
                        line = messages.get(timeout=0.1)
                    except Empty:
                        continue
                    if line is None:
                        if process.wait(timeout=5) or final is None:
                            raise subprocess.CalledProcessError(process.returncode, process.args)
                        return final
                    message = json.loads(line)
                    if isinstance(message, dict):
                        final = message
                    else:
                        yield message
                return None
            finally:
                if process.poll() is None:
                    stop_worker(process)
                reader.join(timeout=1)


def claim(marker):
    # Exactly one of completion and cancellation can remove the running marker.
    try:
        marker.unlink()
        return True
    except FileNotFoundError:
        return False


@login_required
@require_POST
def run_checks(request):
    if not is_admin(request):
        return JsonResponse({'error': 'Admin access required.'}, status=403)
    section = request.POST.get('section')
    if section != 'all' and section not in SECTIONS:
        return JsonResponse({'error': 'Unknown section.'}, status=400)
    action = request.POST.get('action', 'start')
    run_id = request.POST.get('run_id', uuid.uuid4().hex if action == 'start' else '')
    if action not in ('start', 'cancel', 'launch', 'progress') or not re.fullmatch('[a-f0-9]{32}', run_id):
        return JsonResponse({'error': 'Invalid test request.'}, status=400)
    marker = Path(tempfile.gettempdir()) / f'swamp-check-{request.user.pk}-{section}-{run_id}'
    if action == 'cancel':
        cancelling = claim(marker)
        return JsonResponse({'cancelling': cancelling}, status=200 if cancelling else 409)
    key = f'check-progress:{request.user.pk}:{section}:{run_id}'
    if action == 'progress':
        snapshot = cache.get(key)
        if snapshot is None:
            return JsonResponse({'error': 'Run unavailable.'}, status=404)
        return JsonResponse(snapshot)
    keys = SECTIONS if section == 'all' else [section]
    run = {'user': request.user.pk, 'id': run_id, 'section': section,
           'total': sum(len(SECTIONS[k][1]) for k in keys), 'started': int(time.time() * 1000)}
    if request.POST.get('console_only') == '1':
        run['consoleOnly'] = True
    if action == 'launch':
        # The response can disconnect on navigation without closing the worker.
        messages = Queue()
        Thread(target=background_run, args=(run, marker, key, messages), daemon=True).start()
        events = iter(messages.get, None)
    else:
        events = run_events(run, marker)
    if action == 'launch' or request.headers.get('Accept') == 'application/x-ndjson':
        response = StreamingHttpResponse(encode_events(events), content_type='application/x-ndjson')
        response['Cache-Control'] = 'no-store'
        response['X-Accel-Buffering'] = 'no'
        return response
    # Keep the existing single-response API for non-streaming clients.
    for event in events:
        if 'reports' in event:
            return JsonResponse(event['reports'])
        if 'error' in event or 'cancelled' in event:
            return JsonResponse(event, status=event.get('status', 200))


def background_run(run, marker, key, messages):
    snapshot = {'partial': {}}
    try:
        cache.set(key, snapshot, timeout=120)
        for event in run_events(run, marker):
            if 'section' in event:
                snapshot['partial'].setdefault(event['section'], {}).update(event['results'])
            else:
                snapshot.update(event)
            cache.set(key, snapshot, timeout=120)
            messages.put(event)
    except Exception:
        logging.getLogger(__name__).exception('Background checks interrupted')
        error = {'error': 'Testing was interrupted. Previous results kept.'}
        messages.put(error)
        cache.set(key, error, timeout=120)
    finally:
        messages.put(None)
        connections.close_all()


def encode_events(events):
    try:
        for event in events:
            yield json.dumps(event) + '\n'
    finally:
        if hasattr(events, 'close'):
            events.close()


def row_results(rows, outcomes):
    results = {}
    for label, probes in rows:
        names = probes.split('+')
        if any(outcomes.get(name) is False for name in names):
            results[label] = False
        elif all(name in outcomes for name in names):
            results[label] = None if any(outcomes[name] is None for name in names) else True
    return results


def run_events(run, marker):
    if not cache.add(RUN_LOCK, run, timeout=100):
        yield {'error': 'Tests are already running.', 'status': 409}
        return
    try:
        final = yield from check_results(run['section'], marker)
    finally:
        cache.delete(RUN_LOCK)
    yield final


def check_results(section, marker):
    keys = list(SECTIONS) if section == 'all' else [section]
    try:
        marker.touch(mode=0o600, exist_ok=False)
        worker = execute_checks(section, marker)
        partial = {}
        sent = {key: {} for key in keys}
        try:
            while True:
                try:
                    name, passed = next(worker)
                except StopIteration as done:
                    outcomes = done.value
                    break
                partial[name] = passed
                for key in keys:
                    current = row_results(SECTIONS[key][1], partial)
                    updates = {label: value for label, value in current.items()
                               if label not in sent[key] or sent[key][label] != value}
                    if updates:
                        sent[key].update(updates)
                        yield {'section': key, 'results': updates}
        finally:
            worker.close()
            completed = claim(marker)
        if not completed or outcomes is None:
            return {'cancelled': True}
        finished = timezone.now()
        with transaction.atomic():
            for key in keys:
                rows = SECTIONS[key][1]
                results = row_results(rows, outcomes)
                if len(results) != len(rows):
                    raise ValueError('Incomplete test results')
                TestReport.objects.update_or_create(
                    section=key, defaults={'finished': finished, 'results': results})
        return {'reports': reports()}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        logging.getLogger(__name__).exception('Admin test worker failed')
        return {'error': 'Testing could not finish. Previous results are shown.', 'status': 503}
