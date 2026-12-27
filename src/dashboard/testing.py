"""Admin check endpoints and run lifecycle."""
import logging
import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from queue import Queue
from threading import Thread

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from swamp_works.responses import json_error
from django.http import JsonResponse, StreamingHttpResponse
from django.views.decorators.http import require_POST

from accounts.permissions import is_admin
from swamp_works.constants import CHECK_LOCK_SECONDS
from .check_execution import claim, execute_checks
from .check_progress import background_run, encode_events
from .check_reports import reports, row_results, save_reports
from .checklist import SECTIONS
from .middleware import RUN_LOCK


@login_required
@require_POST
def run_checks(request):
    if not is_admin(request):
        return json_error('Admin access required.', status=403)
    section = request.POST.get('section')
    if section != 'all' and section not in SECTIONS:
        return json_error('Unknown section.')
    action = request.POST.get('action', 'start')
    run_id = request.POST.get('run_id', uuid.uuid4().hex if action == 'start' else '')
    if action not in ('start', 'cancel', 'launch', 'progress') or not re.fullmatch('[a-f0-9]{32}', run_id):
        return json_error('Invalid test request.')
    marker = Path(tempfile.gettempdir()) / f'swamp-check-{request.user.pk}-{section}-{run_id}'
    if action == 'cancel':
        cancelling = claim(marker)
        return JsonResponse({'cancelling': cancelling}, status=200 if cancelling else 409)
    key = f'check-progress:{request.user.pk}:{section}:{run_id}'
    if action == 'progress':
        snapshot = cache.get(key)
        if snapshot is None:
            return json_error('Run unavailable.', status=404)
        return JsonResponse(snapshot)
    keys = SECTIONS if section == 'all' else [section]
    run = {'user': request.user.pk, 'id': run_id, 'section': section,
           'total': sum(len(SECTIONS[k][1]) for k in keys), 'started': int(time.time() * 1000)}
    if request.POST.get('console_only') == '1':
        run['consoleOnly'] = True
    if action == 'launch':
        # The response can disconnect on navigation without closing the worker.
        messages = Queue()
        Thread(target=background_run, args=(run_events(run, marker), key, messages), daemon=True).start()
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


def run_events(run, marker):
    if not cache.add(RUN_LOCK, run, timeout=CHECK_LOCK_SECONDS):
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
        save_reports(keys, outcomes)
        return {'reports': reports()}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        logging.getLogger(__name__).exception('Admin test worker failed')
        return {'error': 'Testing could not finish. Previous results are shown.', 'status': 503}
