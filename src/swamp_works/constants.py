"""Durations shared by the application and its background workers."""
from datetime import timedelta

ADMIN_TOKEN_LIFETIME = timedelta(hours=48)
HISTORY_LIFETIME = timedelta(days=1)
CODE_LIFETIME = timedelta(minutes=10)
CODE_RESEND_DELAY = timedelta(minutes=1)
CODE_ATTEMPTS = 5

REPORT_LIFETIME = timedelta(days=7)
CHECK_TIMEOUT_SECONDS = 90
# Allow the worker to exit before releasing the lock and expiring progress.
CHECK_LOCK_SECONDS = CHECK_TIMEOUT_SECONDS + 10
CHECK_PROGRESS_SECONDS = CHECK_LOCK_SECONDS + 20
