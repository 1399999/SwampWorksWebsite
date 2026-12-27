"""Stream live events and keep a snapshot for clients changing pages."""
import json
import logging

from django.core.cache import cache
from django.db import connections

from swamp_works.constants import CHECK_PROGRESS_SECONDS


def background_run(events, key, messages):
    snapshot = {'partial': {}}
    try:
        cache.set(key, snapshot, timeout=CHECK_PROGRESS_SECONDS)
        for event in events:
            if 'section' in event:
                snapshot['partial'].setdefault(event['section'], {}).update(event['results'])
            else:
                snapshot.update(event)
            cache.set(key, snapshot, timeout=CHECK_PROGRESS_SECONDS)
            messages.put(event)
    except Exception:
        logging.getLogger(__name__).exception('Background checks interrupted')
        error = {'error': 'Testing was interrupted. Previous results kept.'}
        messages.put(error)
        cache.set(key, error, timeout=CHECK_PROGRESS_SECONDS)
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
