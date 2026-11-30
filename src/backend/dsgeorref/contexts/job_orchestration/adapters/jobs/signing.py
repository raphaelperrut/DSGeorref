"""Ed25519 signatures of scheduler bundles (ADR-061, EPIC-104 Lote 4).

The installation names the private key file in DSGEOREF_BUNDLE_SIGNING_KEY (PEM PKCS#8 or
OpenSSH), with an optional passphrase in DSGEOREF_BUNDLE_SIGNING_PASSPHRASE. The key is read
when a bundle is signed and never written anywhere. A bundle is signed over its canonical
JSON without `signature`; `keyId` is the SHA-256 of the raw public key.
"""

import base64
import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from dsgeorref.contexts.job_orchestration.domain.jobs.bundle import canonical, digest

KEY = "DSGEOREF_BUNDLE_SIGNING_KEY"
PASSPHRASE = "DSGEOREF_BUNDLE_SIGNING_PASSPHRASE"  # nosec B105: the variable's name, not a secret
ALGORITHM = "Ed25519"
RAW = (serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def key_id(public: Ed25519PublicKey) -> str:
    return hashlib.sha256(public.public_bytes(*RAW)).hexdigest()


def load_private(data: bytes, passphrase: bytes | None = None) -> Ed25519PrivateKey:
    """An Ed25519 private key in PEM PKCS#8 or OpenSSH form; ValueError otherwise."""
    if b"OPENSSH PRIVATE KEY" in data:
        try:
            key: Any = serialization.load_ssh_private_key(data, passphrase)
        except UnsupportedAlgorithm as error:
            # An OpenSSH key under a passphrase needs bcrypt, which this product does not
            # ship: convert it once to PEM PKCS#8 (`ssh-keygen -p -m PKCS8 -f KEY`).
            raise ValueError("passphrase-protected OpenSSH key: use PEM PKCS#8") from error
    else:
        key = serialization.load_pem_private_key(data, passphrase)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("not an Ed25519 key")
    return key


def load_public(data: bytes) -> Ed25519PublicKey:
    """An Ed25519 public key as PEM or as an OpenSSH `ssh-ed25519` line; ValueError otherwise."""
    text = data.strip()
    if text.startswith(b"ssh-"):
        key: Any = serialization.load_ssh_public_key(text)
    else:
        key = serialization.load_pem_public_key(text)
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("not an Ed25519 key")
    return key


def signer_from(env: Mapping[str, str]) -> Ed25519PrivateKey | None:
    """The configured signing key, or None when the installation has none."""
    path = env.get(KEY)
    if not path:
        return None
    secret = env.get(PASSPHRASE)
    return load_private(Path(path).read_bytes(), secret.encode() if secret else None)


def sign(document: dict[str, Any], key: Ed25519PrivateKey) -> dict[str, Any]:
    """The bundle with its signature over the canonical JSON without `signature`."""
    body = {k: v for k, v in document.items() if k != "signature"}
    value = base64.b64encode(key.sign(canonical(body))).decode()
    return {**body, "signature": {"algorithm": ALGORITHM, "keyId": key_id(key.public_key()),
                                  "value": value}}  # fmt: skip


def verify(document: Mapping[str, Any], public: Ed25519PublicKey) -> bool:
    """True when the SHA-256 and the Ed25519 signature both hold for this key."""
    integrity, signature = document.get("integrity"), document.get("signature")
    if not isinstance(integrity, Mapping) or not isinstance(signature, Mapping):
        return False
    if integrity.get("digest") != digest(document) or signature.get("keyId") != key_id(public):
        return False
    try:
        raw = base64.b64decode(str(signature.get("value")), validate=True)
        body = {k: v for k, v in document.items() if k != "signature"}
        public.verify(raw, canonical(body))
    except (InvalidSignature, ValueError):
        return False
    return True
