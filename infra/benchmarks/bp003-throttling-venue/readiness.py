"""Development-only venue operations; no benchmark or production policy."""
import hashlib
import json
import os
from pathlib import Path
import ssl
import sys
from tempfile import NamedTemporaryFile
import time

CONFIG = Path('/run/venue')
VENUE = Path('/venue')
sys.path.insert(0, '/workspace/src/backend')


def read(name):
    return json.loads((CONFIG / name).read_text())


def output(value):
    print(json.dumps(value, sort_keys=True), flush=True)


def prepare():
    from datetime import UTC, datetime, timedelta
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    profile = json.loads((VENUE / 'readiness-profile.json').read_text())
    assert profile['PROFILE_PURPOSE'] == 'DEVELOPMENT_READINESS_ONLY'
    assert all(profile[k] is False for k in ('PROFILE_APPROVED', 'PROFILE_PROMOTABLE',
               'PROFILE_AUTHORITY_FOR_BP003', 'PROFILE_AUTHORITY_FOR_AP003'))
    assert Path('/pgdata/venue/PG_VERSION').read_text().strip() == '18'
    assert (CONFIG / 'api-secrets.json').is_file(), 'existing venue credentials required'
    for key, filename in [('security_profile', 'security-profile.json'),
                          ('throttle_profile', 'throttle-profile.json')]:
        (CONFIG / filename).write_text(json.dumps(profile[key]))
    # Same ephemeral localhost TLS mechanism as test_development_surface._tls_files.
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
    now = datetime.now(UTC)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1))
            .not_valid_after(now + timedelta(minutes=10))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')]), False)
            .sign(key, hashes.SHA256()))
    (CONFIG / 'cert.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path = CONFIG / 'key.pem'
    with NamedTemporaryFile(dir=CONFIG, delete=False) as key_file:
        temporary = Path(key_file.name)
        key_file.write(key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        os.fchmod(key_file.fileno(), 0o400)
    os.chown(temporary, 57439, 57439)
    temporary.replace(key_path)
    output({'prepare': 'PASS', 'purpose': profile['PROFILE_PURPOSE'],
            'certificate_sha256': hashlib.sha256((CONFIG / 'cert.pem').read_bytes()).hexdigest()})


def configure():
    from psycopg.conninfo import make_conninfo
    secret = read('api-secrets.json')
    os.environ.update({
        'DSGEOREF_IDENTITY_MODE': 'development',
        'DSGEOREF_IDENTITY_DSN': make_conninfo(dbname='bp003_readiness', user='venue',
            password=secret['password'], host='127.0.0.1'),
        'DSGEOREF_IDENTITY_ORIGIN': 'https://localhost:8443',
        'DSGEOREF_IDENTITY_SECURITY_PROFILE': str(CONFIG / 'security-profile.json'),
        'DSGEOREF_IDENTITY_THROTTLE_PROFILE': str(CONFIG / 'throttle-profile.json'),
        'DSGEOREF_IDENTITY_POLICY': '/workspace/contracts/contexts/identity_access/plt/usuarios-e-papeis-da-instancia/policy.json',
        'DSGEOREF_IDENTITY_REPLAY_KEY_HEX': secret['replay'],
        'DSGEOREF_IDENTITY_THROTTLE_KEY_HEX': secret['throttle'],
    })


def validate_profile():
    from dataclasses import replace
    from dsgeorref.contexts.identity_access.adapters.local_identity.asgi import _security_profile
    from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
    from dsgeorref.contexts.identity_access.domain.local_identity.web import WebPolicy, Provenance
    from dsgeorref.contexts.identity_access.application.local_identity.throttling import LoginThrottleProfile
    p = _security_profile(CONFIG / 'security-profile.json', development=True)
    p.validate()
    LoginThrottleProfile(**read('throttle-profile.json'))
    rejected = 0
    for invalid in (replace(p, approved=True), replace(p, version='production-readiness'),
                    replace(p, development=False)):
        try:
            invalid.validate()
        except Denied:
            rejected += 1
    assert rejected == 3
    try:
        WebPolicy('http://localhost:8443')
    except Denied:
        pass
    else:
        raise AssertionError('HTTP origin accepted')
    policy = WebPolicy('https://localhost:8443')
    try:
        policy.validate(Provenance('https://other.invalid', 'cross-site'))
    except Denied:
        pass
    else:
        raise AssertionError('cross-origin accepted')
    output({'development_profile': 'PASS', 'fail_closed': 'PASS', 'approved': p.approved,
            'version': p.version, 'https_required': True, 'provenance_rejection': 'PASS'})


def certificate_sha256():
    return hashlib.sha256((CONFIG / 'cert.pem').read_bytes()).hexdigest()


def mark_database():
    import psycopg

    configure()
    with psycopg.connect(os.environ['DSGEOREF_IDENTITY_DSN']) as conn:
        conn.execute('INSERT INTO public.venue_readiness_marker VALUES (2, %s) '
                     'ON CONFLICT (id) DO UPDATE SET value = EXCLUDED.value',
                     (certificate_sha256(),))
    inspect_database()


def inspect_database():
    import psycopg
    configure()
    with psycopg.connect(os.environ['DSGEOREF_IDENTITY_DSN']) as conn:
        values = {name: conn.execute('SHOW ' + name).fetchone()[0] for name in
                  ('server_version', 'fsync', 'synchronous_commit', 'full_page_writes',
                   'data_checksums', 'data_directory')}
        assert values['server_version'].startswith('18.')
        assert all(values[k] == 'on' for k in ('fsync', 'synchronous_commit', 'full_page_writes', 'data_checksums'))
        assert conn.execute('SELECT value FROM public.venue_readiness_marker WHERE id=1').fetchone()[0] == 'development-readiness-only'
        assert conn.execute('SELECT value FROM public.venue_readiness_marker WHERE id=2').fetchone()[0] == certificate_sha256()
        assert conn.execute('SELECT 1').fetchone()[0] == 1
        values['migration'] = conn.execute('SELECT version_num FROM identity.alembic_version').fetchone()[0]
        output({'POSTGRES_CONNECTIVITY': 'PASS', 'durability_settings': values,
                'prior_marker': 'PASS', 'committed_marker_sha256': certificate_sha256()})


def probe():
    import http.client
    context = ssl.create_default_context(cafile=str(CONFIG / 'cert.pem'))
    conn = http.client.HTTPSConnection('localhost', 8443, context=context, timeout=2)
    try:
        conn.connect()
        tls_version, cipher = conn.sock.version(), conn.sock.cipher()
        conn.request('DELETE', '/api/v1/auth/session')
        response = conn.getresponse()
        body = json.loads(response.read())
        assert response.status == 401 and body['code'] == 'unauthorized'
    finally:
        conn.close()
    return {'API_READINESS': 'PASS', 'TLS_BINDING': 'PASS_DEVELOPMENT_LOOPBACK',
            'unauthenticated_status': 401, 'cipher': cipher, 'tls_version': tls_version,
            'certificate_sha256': certificate_sha256()}


mode = sys.argv[1]
if mode == 'prepare':
    prepare()
elif mode == 'mark-database':
    validate_profile()
    mark_database()
elif mode == 'database-check':
    inspect_database()
elif mode == 'api':
    import uvicorn
    configure()
    validate_profile()
    uvicorn.run('dsgeorref.contexts.identity_access.adapters.local_identity.asgi:create_development_app',
                factory=True, host='127.0.0.1', port=8443, workers=1,
                proxy_headers=False, access_log=False,
                ssl_keyfile=str(CONFIG / 'key.pem'), ssl_certfile=str(CONFIG / 'cert.pem'))
elif mode == 'generator':
    output({'generator': 'IDLE_READINESS_ONLY', 'benchmark': False})
    time.sleep(3600)
elif mode == 'probe':
    output(probe())
elif mode == 'measurement':
    output({'measurement': 'IDLE_NO_LOAD'})
    time.sleep(3600)
else:
    raise ValueError('unknown readiness mode')
