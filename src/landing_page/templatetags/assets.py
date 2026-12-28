"""Content-based cache keys for local static assets."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@lru_cache(maxsize=256)
def _digest(path, modified_ns, size):
    # The stat fields invalidate the cached digest after a local edit.
    return sha256(path.read_bytes()).hexdigest()[:16]


@register.simple_tag
def versioned_static(name):
    url = static(name)
    source = finders.find(name)
    if not source or '?' in url:
        return url
    path = Path(source)
    try:
        info = path.stat()
        version = _digest(path, info.st_mtime_ns, info.st_size)
    except OSError:
        return url
    return f'{url}?v={version}'
