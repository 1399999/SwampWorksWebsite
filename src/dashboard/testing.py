import json
import logging
import os
import subprocess
import sys
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .checklist import SECTIONS
from .models import TestReport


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


@login_required
@require_POST
def run_checks(request):
    if not request.session.get('is_admin'):
        return JsonResponse({'error': 'Admin access required.'}, status=403)
    section = request.POST.get('section')
    if section != 'all' and section not in SECTIONS:
        return JsonResponse({'error': 'Unknown section.'}, status=400)
    if not cache.add('admin-checks-running', True, timeout=100):
        return JsonResponse({'error': 'Tests are already running.'}, status=409)
    try:
        # Use this deployment's interpreter and packages, including virtual environments.
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path), DEBUG='True')
        process = subprocess.run(
            [sys.executable, '-m', 'dashboard.check_worker', section],
            cwd=settings.BASE_DIR, env=env, capture_output=True, timeout=90, check=True,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        outcomes = json.loads(process.stdout)
        finished = timezone.now()
        with transaction.atomic():
            for key in SECTIONS if section == 'all' else [section]:
                results = {}
                for label, probes in SECTIONS[key][1]:
                    checks = [outcomes[name] for name in probes.split('+')]
                    results[label] = False if False in checks else None if None in checks else True
                TestReport.objects.update_or_create(
                    section=key, defaults={'finished': finished, 'results': results})
        return JsonResponse(reports())
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        logging.getLogger(__name__).exception('Admin test worker failed')
        return JsonResponse({'error': 'Testing could not finish. Previous results are shown.'}, status=503)
    finally:
        cache.delete('admin-checks-running')
