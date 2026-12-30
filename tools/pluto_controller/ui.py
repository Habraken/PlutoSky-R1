#!/usr/bin/env python3
"""Local browser UI. Audio stays on the desktop Python/PortAudio process."""
import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import signal
import threading
import webbrowser

from receiver import BusyError, Receiver, tuning, RADIOS
from profiles import ProfileStore


def make_server(receiver, port=0, profiles=None):
    token = secrets.token_urlsafe(32)
    page = Path(__file__).with_name('receiver.html').read_bytes()
    def state():
        return {**receiver.snapshot(), 'connection_profiles': profiles.list() if profiles else []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def respond(self, code, body, content_type='application/json'):
            if content_type == 'application/json':
                body = json.dumps(body, allow_nan=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self, api=False):
            expected = f'127.0.0.1:{self.server.server_port}'
            if self.headers.get('Host') != expected:
                self.respond(403, {'error': 'Local access only'})
                return False
            origin = self.headers.get('Origin')
            if origin is not None and origin != 'http://' + expected:
                self.respond(403, {'error': 'Invalid origin'})
                return False
            if api and not hmac.compare_digest(self.headers.get('X-Receiver-Token', ''), token):
                self.respond(403, {'error': 'Open the private UI link printed in the terminal'})
                return False
            return True

        def do_GET(self):
            if not self.allowed(api=self.path.startswith('/api/')):
                return
            if self.path == '/':
                self.respond(200, page, 'text/html; charset=utf-8')
            elif self.path == '/api/state':
                self.respond(200, state())
            else:
                self.respond(404, {'error': 'Not found'})

        def do_POST(self):
            if not self.allowed(api=True):
                return
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 4096:
                    raise ValueError('Invalid request size')
                self.connection.settimeout(5)
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError('Expected a JSON object')
                if self.path == '/api/profiles':
                    if profiles is None:raise ValueError('Profile persistence is not configured')
                    if data.get('action') == 'save':
                        item = profiles.save(data)
                        self.respond(200, {'profiles': profiles.list(), 'selected': item['id']})
                    elif data.get('action') == 'delete':
                        profiles.delete(data.get('id'))
                        self.respond(200, {'profiles': profiles.list(), 'selected': ''})
                    else:raise ValueError('Unknown profile action')
                    return
                if self.path != '/api/action':
                    self.respond(404, {'error': 'Not found'})
                    return
                receiver.execute(data['action'], data)
                self.respond(200, state())
            except BusyError as exc:
                self.respond(409, {'error': str(exc)})
            except (ValueError, KeyError, TypeError) as exc:
                self.respond(400, {'error': str(exc)})
            except Exception as exc:
                self.respond(500, {'error': str(exc)})

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    return server, f'http://127.0.0.1:{server.server_port}/#{token}'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='')
    parser.add_argument('--radio', choices=tuple(RADIOS), default='pluto')
    parser.add_argument('--backend', help='Override the selected radio backend path')
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--device', default='', help='Initial PortAudio device name or index')
    parser.add_argument('--audio-profile', choices=('auto', 'buffered-stereo'), default='auto',
                        help='Use buffered-stereo to test stereo output with higher device latency')
    parser.add_argument('--volume', type=float, default=.4, help='Initial volume, 0 to 1')
    parser.add_argument('--frequency-mhz', default='430.100', help='Initial station frequency in MHz')
    parser.add_argument('--mode', choices=('nbfm', 'wbfm'), default='nbfm')
    parser.add_argument('--ssh-option', action='append', default=[],
                        help='OpenSSH setting, such as IdentityFile=PATH; repeat as needed')
    parser.add_argument('--ssh-config', type=Path, help='SSH config with per-host keys and identity checks')
    parser.add_argument('--identity-file', default='', help='Optional SSH identity file for the initial target')
    parser.add_argument('--profiles', type=Path,
                        default=Path(__file__).resolve().parents[2]/'local/pluto-controller/profiles.local.json',
                        help='Local saved connection profiles (no passwords or private-key contents)')
    parser.add_argument('--local-backend', type=Path, help='Native backend for development')
    parser.add_argument('--input', type=Path, help='Development IQ recording')
    parser.add_argument('--discard', action='store_true', help='Development only: discard audio')
    args = parser.parse_args()
    if not 0 <= args.volume <= 1:
        parser.error('--volume must be between 0 and 1')
    try:
        tuning({'frequency_mhz':args.frequency_mhz,'mode':args.mode})
    except ValueError as exc:
        parser.error(str(exc))
    if args.input and not args.local_backend:
        parser.error('--input requires --local-backend')
    try:
        profiles = ProfileStore(args.profiles)
    except (ValueError, OSError) as exc:
        parser.error('Cannot load connection profiles: '+str(exc))
    receiver = Receiver(host=args.host, backend=args.backend, radio=args.radio, identity_file=args.identity_file,
                        local_backend=args.local_backend.resolve() if args.local_backend else None,
                        input_file=args.input.resolve() if args.input else None, discard=args.discard,
                        ssh_options=args.ssh_option, ssh_config=args.ssh_config,
                        device=args.device, volume=args.volume,
                        frequency_mhz=args.frequency_mhz, mode=args.mode,
                        audio_profile=args.audio_profile)
    server, url = make_server(receiver, args.port, profiles)
    def shutdown(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, shutdown)
    if hasattr(signal, 'SIGHUP'):
        signal.signal(signal.SIGHUP, shutdown)
    print('Radio receiver: ' + url, flush=True)
    print('Use Stop before closing the page. Ctrl+C here exits and restores RX settings.', flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        receiver.close()


if __name__ == '__main__':
    main()
