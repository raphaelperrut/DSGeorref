"""What each mode of the identity composition reads from the environment, fail closed."""

import json
import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from dsgeorref.contexts.identity_access.application.local_identity.throttling import (
    LoginThrottle,
    LoginThrottleProfile,
)
from dsgeorref.contexts.identity_access.domain.local_identity.policy import SecurityProfile
from dsgeorref.contexts.identity_access.domain.local_identity.web import WebPolicy
from psycopg.conninfo import conninfo_to_dict, make_conninfo


def security_profile(path: Path, *, development: bool = False) -> SecurityProfile:
    profile = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(profile["version"], str) or profile.pop("development", False) is not False:
        raise ValueError("invalid profile version")
    for key in ("session_absolute", "session_idle", "pat_lifetime", "oidc_lifetime"):
        seconds = profile[key]
        if type(seconds) not in (int, float):
            raise ValueError("invalid lifetime")
        profile[key] = timedelta(seconds=seconds)
    if type(profile["io_timeout"]) not in (int, float):
        raise ValueError("invalid timeout")
    return SecurityProfile(**profile, development=development)


Settings = tuple[str, SecurityProfile, WebPolicy, LoginThrottle]


def server_settings() -> Settings:
    """The installed server (EPIC-113, ADR-079): any HTTPS origin, approved profiles only."""
    if os.environ["DSGEOREF_IDENTITY_MODE"] != "server":
        raise ValueError("not an installed server")
    settings = _settings(development=False)
    if not settings[3].profile.version.startswith("server-"):
        raise ValueError("a server requires its own throttle profile")
    return settings


def development_settings() -> Settings:
    origin = os.environ["DSGEOREF_IDENTITY_ORIGIN"]
    if os.environ["DSGEOREF_IDENTITY_MODE"] != "development" or urlsplit(origin).hostname not in {
        "127.0.0.1",
        "::1",
        "localhost",
    }:
        raise ValueError("development requires a loopback origin")
    return _settings(development=True)


def _settings(*, development: bool) -> Settings:
    profile = security_profile(
        Path(os.environ["DSGEOREF_IDENTITY_SECURITY_PROFILE"]),
        development=development,
    )
    config = Path(os.environ["DSGEOREF_IDENTITY_THROTTLE_PROFILE"])
    throttle = LoginThrottle(
        LoginThrottleProfile(**json.loads(config.read_text(encoding="utf-8"))),
        bytes.fromhex(os.environ["DSGEOREF_IDENTITY_THROTTLE_KEY_HEX"]),
    )
    dsn = os.environ["DSGEOREF_IDENTITY_DSN"]
    settings = conninfo_to_dict(dsn)
    host = settings.get("host")
    if not settings.get("dbname") or host not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("PostgreSQL must be on this computer")
    address = settings.get("hostaddr", "127.0.0.1" if host == "localhost" else host)
    if address not in {"127.0.0.1", "::1"}:
        raise ValueError("PostgreSQL must answer on a loopback address")
    origin = WebPolicy(os.environ["DSGEOREF_IDENTITY_ORIGIN"])
    return make_conninfo(dsn, hostaddr=address), profile, origin, throttle
