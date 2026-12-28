"""Run only the predefined admin checks in a disposable process."""
import contextlib
import inspect
import pkgutil
from importlib import import_module
import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import django
from django.conf import settings
from django.core.management import call_command
from django.test import TestCase
from django.test.utils import setup_test_environment

from .checklist import SECTIONS


def configure(root):
    os.environ['DJANGO_SETTINGS_MODULE'] = 'swamp_works.settings'
    os.environ['DEBUG'] = 'True'
    settings.DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
    settings.CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
    settings.STORAGES = {
        'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    }
    settings.MEDIA_ROOT = root
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    settings.ADMIN_EMAIL = 'review@example.com'
    settings.ADMIN_PASSKEY = 'test-only'
    settings.SECRET_KEY = 'disposable-testing-key'
    settings.GITHUB_ORG = settings.GITHUB_APP_ID = ''
    settings.GITHUB_INSTALLATION_ID = settings.GITHUB_PRIVATE_KEY_PATH = ''
    settings.PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
    django.setup()
    setup_test_environment()
    from django.db import connection
    if connection.vendor != 'sqlite' or connection.settings_dict['NAME'] != ':memory:':
        raise RuntimeError('Checks require a disposable database.')
    call_command('migrate', verbosity=0, interactive=False)
    call_command('flush', verbosity=0, interactive=False)


def run(section, root, progress):
    from landing_page import tests
    from . import probes
    from .browser_checks import browser_checks

    names = list(dict.fromkeys(name for key, (_, rows) in SECTIONS.items() if section in ('all', key)
             for _, spec in rows for name in spec.split('+')))
    cases = {}
    modules = (import_module(info.name) for package in (tests, probes)
               for info in pkgutil.iter_modules(package.__path__, package.__name__ + '.'))
    for module in modules:
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ == module.__name__ and issubclass(cls, TestCase):
                for method in unittest.defaultTestLoader.getTestCaseNames(cls):
                    cases[method[5:]] = cls(method)
    outcomes = {}
    browser = {name for name in names if name.startswith('ui_')}
    for name in names:
        if name in browser:
            continue
        result = unittest.TestResult()
        unittest.TestSuite([cases[name]]).run(result)
        outcomes[name] = result.wasSuccessful() and result.testsRun == 1 and not result.skipped
        progress(name, outcomes[name])
        for case, reason in result.errors + result.failures:
            print(case, reason, file=sys.stderr)
    if browser:
        outcomes.update(browser_checks(root, browser, progress))
    return outcomes


def progress(name, result):
    if len(sys.argv) > 2:
        print(json.dumps([name, result]), file=sys.__stdout__, flush=True)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp, contextlib.redirect_stdout(sys.stderr), \
            patch.object(socket.socket, 'connect', side_effect=OSError('Offline test')):
        configure(temp)
        results = run(sys.argv[1], Path(temp), progress)
    print(json.dumps(results))
