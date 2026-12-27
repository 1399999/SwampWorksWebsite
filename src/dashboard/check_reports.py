"""Aggregate probe outcomes and atomically publish completed reports."""
from django.db import transaction
from django.utils import timezone

from swamp_works.constants import REPORT_LIFETIME
from .checklist import SECTIONS
from .models import TestReport


def reports():
    now = timezone.now()
    data = {}
    for report in TestReport.objects.all():
        expiry = report.finished + REPORT_LIFETIME
        data[report.section] = {
            'finished': report.finished.isoformat(),
            'remaining': max(0, int((expiry - now).total_seconds() * 1000)),
            'results': report.results if expiry > now else {},
        }
    return data


def row_results(rows, outcomes):
    results = {}
    for label, probes in rows:
        names = probes.split('+')
        if any(outcomes.get(name) is False for name in names):
            results[label] = False
        elif all(name in outcomes for name in names):
            results[label] = None if any(outcomes[name] is None for name in names) else True
    return results


@transaction.atomic
def save_reports(keys, outcomes):
    finished = timezone.now()
    for key in keys:
        rows = SECTIONS[key][1]
        results = row_results(rows, outcomes)
        if len(results) != len(rows):
            raise ValueError('Incomplete test results')
        TestReport.objects.update_or_create(
            section=key, defaults={'finished': finished, 'results': results})
