"""Run and stop an isolated check worker."""
import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import time
from queue import Empty, Queue
from threading import Thread

from django.conf import settings

from swamp_works.constants import CHECK_TIMEOUT_SECONDS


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
            deadline = time.monotonic() + CHECK_TIMEOUT_SECONDS
            try:
                final = None
                while marker.exists():
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(process.args, CHECK_TIMEOUT_SECONDS)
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
