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

from landing_page.views import INLINE_TYPES


def browser_checks(root, names):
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
                             'inline_extensions': list(INLINE_TYPES)},
                            request=RequestFactory().get('/'))
    scripts = settings.BASE_DIR/'landing_page/static/landing_page/js'
    page = re.sub(r'<script[^>]+src="[^"]+"[^>]*></script>', '', page)
    policy = """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'">"""
    page = page.replace('<head>', '<head>' + policy)
    def script(source):
        return '<script>' + source + '</script>'
    prelude = script('window.fetch = async () => Response.json({files:[]});')
    for name in ['file-editor', 'version-history']:
        prelude += script((scripts/(name+'.js')).read_text(encoding='utf8'))
    page = page.replace('<script>', prelude + '<script>', 1)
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
