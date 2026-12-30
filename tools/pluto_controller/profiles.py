"""Local connection targets. No passwords, private keys or board assignments."""
import json
import os
from pathlib import Path
import tempfile
import threading
import uuid

RADIOS = {'pluto': '/run/plutosky/backend',
          'cariboulite': '/home/pi/.local/bin/cariboulite-rx-backend'}


def connection(data):
    radio = data.get('radio', 'pluto')
    if radio not in RADIOS:
        raise ValueError('Choose PlutoSky or CaribouLite')
    host = str(data.get('host', '')).strip()
    if not host or host.startswith('-') or any(c.isspace() or ord(c) < 32 for c in host):
        raise ValueError('Enter an SSH destination, such as radio@192.168.6.97')
    backend = str(data.get('backend') or RADIOS[radio]).strip()
    if not backend.startswith('/') or any(c in backend for c in '\r\n\0'):
        raise ValueError('Enter an absolute backend path on the radio host')
    identity = str(data.get('identity_file', '')).strip()
    if any(c in identity for c in '\r\n\0'):
        raise ValueError('Invalid identity key file path')
    if any(len(value) > 1024 for value in (host, backend, identity)):
        raise ValueError('Connection field is too long')
    return {'radio': radio, 'host': host, 'backend': backend, 'identity_file': identity}


class ProfileStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self._read()  # Report corrupt/unsupported files before starting the UI.

    def _read(self):
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text())
        if not isinstance(data, dict) or data.get('version') != 1:
            raise ValueError('Unsupported connection-profile file version')
        profiles = data.get('profiles')
        if not isinstance(profiles, list) or len(profiles) > 100:
            raise ValueError('Invalid connection-profile list')
        result = []
        for item in profiles:
            if not isinstance(item, dict):raise ValueError('Invalid connection profile')
            identifier, name = item.get('id'), item.get('name')
            if not isinstance(identifier, str) or not identifier or len(identifier) > 64:
                raise ValueError('Invalid profile identifier')
            if not isinstance(name, str) or not name.strip() or len(name) > 80:
                raise ValueError('Give the connection profile a name (up to 80 characters)')
            result.append({'id': identifier, 'name': name.strip(), **connection(item)})
        if len({item['id'] for item in result}) != len(result):
            raise ValueError('Duplicate profile identifiers')
        return result

    def list(self):
        with self.lock:
            return self._read()

    def _write(self, profiles):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                             prefix=self.path.name+'.', delete=False) as f:
                temporary = f.name
                json.dump({'version': 1, 'profiles': profiles}, f, indent=2)
                f.write('\n');f.flush();os.fsync(f.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary and os.path.exists(temporary):os.unlink(temporary)

    def save(self, data):
        name = str(data.get('name', '')).strip()
        if not name or len(name) > 80:
            raise ValueError('Give the connection profile a name (up to 80 characters)')
        fields = connection(data)
        identifier = data.get('id')
        with self.lock:
            profiles = self._read()
            if identifier and not any(p['id'] == identifier for p in profiles):
                raise ValueError('Connection profile no longer exists')
            item = {'id': identifier or uuid.uuid4().hex, 'name': name, **fields}
            profiles = [p for p in profiles if p['id'] != item['id']]
            if len(profiles) >= 100:raise ValueError('At most 100 connection profiles are supported')
            profiles.append(item)
            self._write(profiles)
            return item

    def delete(self, identifier):
        with self.lock:
            profiles = self._read()
            if not any(p['id'] == identifier for p in profiles):
                raise ValueError('Connection profile no longer exists')
            self._write([p for p in profiles if p['id'] != identifier])
