"""Render the real file manager in an offline, disposable Chromium profile."""
import json
import os
import re
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from secrets import token_urlsafe

from django.conf import settings
from django.template.loader import render_to_string
from django.test import RequestFactory

from landing_page.file_limits import MAX_FILE_BYTES
from landing_page.file_service import INLINE_TYPES


def browser_checks(root, names, progress):
    unavailable = dict.fromkeys(names, None)
    candidates = [os.getenv('TEST_BROWSER'), 'chromium', 'chromium-browser', 'google-chrome',
                  'chrome', r'C:\Program Files\Google\Chrome\Application\chrome.exe',
                  'msedge', r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe']
    browsers = list(dict.fromkeys(shutil.which(b) for b in candidates if b and shutil.which(b)))
    if not browsers:
        print('No Chromium browser found', file=sys.stderr)
        return unavailable
    page = render_to_string('landing_page/project_files.html',
                            {'sync_enabled': True, 'files_name': 'Demo', 'project_id': 1,
                             'max_file_bytes': MAX_FILE_BYTES, 'inline_extensions': list(INLINE_TYPES)},
                            request=RequestFactory().get('/'))
    scripts = settings.BASE_DIR/'landing_page/static/landing_page/js'
    # Inline the manager assets in the same order as the production template.
    assets = re.findall(r'<script src="[^"]*/landing_page/js/((?:file[s]?-|version-history)[\w-]*\.js)', page)
    css = (scripts.parent/'css/project-files.css').read_text(encoding='utf8')
    page = page.replace('</head>', '<style>' + css + '</style></head>')
    page = re.sub(r'<script[^>]+src="[^"]+"[^>]*></script>', '', page)
    policy = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'">"""
    page = page.replace('<head>', '<head>' + policy)
    def script(source):
        return '<script>' + source + '</script>'
    prelude = script('window.sendProgress = window.fetch.bind(window, location.href); window.fetch = async () => Response.json({files:[]});')
    for name in assets:
        prelude += script((scripts/name).read_text(encoding='utf8'))
    page = page.replace('</body>', prelude + '</body>', 1)
    fixture = '<form id="document-history"></form>'
    fixture += script((scripts/'document-history.js').read_text(encoding='utf8'))
    fixture += script('window.requested = ' + json.dumps(sorted(names)) + ';\n' +
                      Path(__file__).with_name('browser_checks.js').read_text(encoding='utf8'))
    html = page.replace('</body>', fixture+'</body>').encode('utf8')

    # History.pushState needs an HTTP origin to navigate folder query strings.
    # Serve only this synthetic document, never application routes or local files.
    path = '/' + token_urlsafe(24)

    class Fixture(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != path:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def do_POST(self):
            if self.path != path:
                self.send_error(404)
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 256:
                    raise ValueError
                name, passed = json.loads(self.rfile.read(length))
                if name not in names or not isinstance(passed, bool):
                    raise ValueError
            except (ValueError, TypeError):
                self.send_error(400)
                return
            progress(name, passed)
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    try:
        server = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
    except OSError:
        return unavailable
    with server:
        url = f'http://127.0.0.1:{server.server_port}{path}'
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            for index, browser in enumerate(browsers[:2]):
                try:
                    process = subprocess.run([
                        browser, '--headless', '--disable-gpu', '--disable-background-networking',
                        '--no-first-run', '--no-default-browser-check',
                        '--user-data-dir=' + str(root / f'profile-{index}'),
                        '--virtual-time-budget=12000', '--dump-dom', url,
                    ], capture_output=True, timeout=25,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    match = re.search(rb'<output id="check-results">([^<]+)</output>', process.stdout)
                    if match:
                        data = json.loads(match[1])
                        return {name: data.get(name) is True for name in names}
                except (subprocess.SubprocessError, OSError, ValueError) as error:
                    print(error, file=sys.stderr)
        finally:
            server.shutdown()
    return unavailable
