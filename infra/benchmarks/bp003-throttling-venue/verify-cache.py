"""Verify cached wheel payloads and the installed closure of the frozen lock."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tomllib
from zipfile import ZipFile


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def archive_payloads(files):
    archives = {}
    for relative, digest in files.items():
        _, archive, name = relative.split('/', 2)
        archives.setdefault(archive, {})[name] = digest
    return {
        next(name for name in contents if name.endswith('.dist-info/METADATA')): contents
        for contents in archives.values()
    }


def verify_cached_wheels(inputs):
    manifest = json.loads((inputs / 'previous-cache-files.json').read_text())
    expected = archive_payloads({k: v for k, v in manifest.items() if k.startswith('archive-v0/')})
    packages = tomllib.loads(Path('uv.lock').read_text())['package']
    locked_wheels = {
        wheel['url'].rsplit('/', 1)[-1]: wheel['hash'] for package in packages
        for wheel in package.get('wheels', [])
    }
    wheels = sorted((inputs / 'locked-wheels').glob('*.whl'))
    assert len(wheels) == 4, 'the four lock-updated wheels are required'
    for wheel in wheels:
        assert f'sha256:{sha256(wheel.read_bytes())}' == locked_wheels[wheel.name], wheel.name
        with ZipFile(wheel) as archive:
            contents = {entry.filename: sha256(archive.read(entry)) for entry in archive.infolist()
                        if not entry.is_dir()}
        key = next(name for name in contents if name.endswith('.dist-info/METADATA'))
        expected[key] = contents

    cached = inputs / 'cache/archive-v0'
    verified = set()
    for metadata in cached.glob('*/*.dist-info/METADATA'):
        key = metadata.parent.name + '/METADATA'
        assert key in expected, key
        root = metadata.parent.parent
        actual = {path.relative_to(root).as_posix(): sha256(path.read_bytes())
                  for path in root.rglob('*') if path.is_file()}
        assert actual == expected[key], key
        verified.add(key.removesuffix('/METADATA'))
    assert len(verified) >= 37, 'cache lacks the runtime closure'
    (inputs / 'verified-cache.json').write_text(json.dumps(sorted(verified)))
    print(json.dumps({'verified_cached_distributions': len(verified), 'lock_updated_wheels': 4}))


def verify_installed(inputs):
    command = ['.venv/bin/python', '-I', '-B', '-c',
               'import importlib.metadata as m, json, sys; '
               'assert sys.base_prefix == "/usr/local"; '
               'print(json.dumps({d.metadata["Name"].lower().replace("_", "-"): d.version '
               'for d in m.distributions()}))']
    assert 'include-system-site-packages = false' in Path('.venv/pyvenv.cfg').read_text()
    installed = json.loads(subprocess.check_output(command))
    locked = {record['name']: record['version'] for record in
              tomllib.loads(Path('uv.lock').read_text())['package'] if 'source' in record}
    verified = set(json.loads((inputs / 'verified-cache.json').read_text()))
    assert len(installed) == 37 and all(locked.get(name) == version for name, version in installed.items())
    assert all(f'{name.replace("-", "_")}-{version}.dist-info' in verified
               for name, version in installed.items())
    print(json.dumps({'frozen_sync': 'PASS', 'inventory': installed}, sort_keys=True))


if __name__ == '__main__':
    target = Path(sys.argv[1])
    if sys.argv[2:] == ['--installed']:
        verify_installed(target)
    else:
        verify_cached_wheels(target)
