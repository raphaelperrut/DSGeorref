"""Copy exact inputs into dedicated volumes and run the offline materializer."""

import hashlib
from pathlib import Path
import subprocess
import sys


BASELINE = 'ce5a8925d9603cd0eec2d8c482a15824ddee63bf'
HERE = Path(__file__).resolve().parent
COMPOSE = ['docker', 'compose', '-f', str(HERE / 'compose.yaml')]
NAME = 'task0772-v210-materialize'
INPUTS = '/opt/dsgeorref-python-inputs'
DONOR = 'task0773-linux-native-20261115'
VALIDATION = 'dsgeorref-pr1071-validation'
LOCK_EVIDENCE = 'evidence/operations/python-workspace-lock/linux-native-20261115'


def docker_exec(container, *args, **kwargs):
    return subprocess.run(['docker', 'exec', '-i', container, *args], check=True, **kwargs)


def stream(donor, *archive_args, destination):
    with subprocess.Popen(['docker', 'exec', donor, 'tar', '-cf', '-', *archive_args],
                          stdout=subprocess.PIPE) as source:
        docker_exec(NAME, 'tar', '--no-same-owner', '-xf', '-', '-C', destination,
                    stdin=source.stdout)
        if source.wait():
            raise RuntimeError(f'Failed to read inputs from {donor}')


def main(wheels):
    subprocess.run(COMPOSE + ['config', '--quiet'], check=True)
    manifest = subprocess.check_output(['git', 'show', f'{BASELINE}:{LOCK_EVIDENCE}/'
                                        'resume-after-checker/cache-files-before-offline.json'])
    application = subprocess.check_output(['git', 'archive', BASELINE, '--', 'uv.lock',
        'pyproject.toml', 'src/backend',
        'contracts/contexts/identity_access/plt/usuarios-e-papeis-da-instancia/policy.json'])
    print(f'SOURCE_ARCHIVE_SHA256={hashlib.sha256(application).hexdigest()}', flush=True)
    subprocess.run(COMPOSE + ['run', '-d', '--no-deps', '--name', NAME,
                   '--entrypoint', '/bin/sh', 'materialize', '-c', 'sleep 900'], check=True)
    try:
        docker_exec(NAME, 'tar', '--no-same-owner', '-xf', '-', '-C', '/workspace', input=application)
        docker_exec(NAME, 'mkdir', '-p', f'{INPUTS}/cache', f'{INPUTS}/locked-wheels')
        docker_exec(NAME, 'sh', '-c', f'cat > {INPUTS}/previous-cache-files.json', input=manifest)
        stream(DONOR, '-C', INPUTS, 'cpython.tar.gz', 'uv.tar.gz', destination=INPUTS)
        stream(VALIDATION, '-C', '/tmp/candidate1071-cache', '.', destination=f'{INPUTS}/cache')
        config = docker_exec(VALIDATION, 'cat', '/tmp/candidate1071-final-inputs/resolver-config.toml',
                             stdout=subprocess.PIPE).stdout
        docker_exec(NAME, 'sh', '-c', f'cat > {INPUTS}/resolver-config.toml', input=config)
        subprocess.run(['docker', 'cp', str(wheels.resolve()) + '/.',
                        f'{NAME}:{INPUTS}/locked-wheels'], check=True)
        docker_exec(NAME, '/bin/sh', '/venue/frozen.sh')
    finally:
        subprocess.run(['docker', 'rm', '-f', NAME], check=True)


if __name__ == '__main__':
    main(Path(sys.argv[1]))
