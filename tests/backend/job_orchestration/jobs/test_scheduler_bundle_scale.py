"""EPIC-104 Lote 4 at scale: the bundle and the replay of a 300-stage job.

Another project's batch of 50 stages waits while the job runs (its window opens 8 images
at a time), so admission snapshots carry those waiting stages in the governor's view.
The bundle of the job is built, signed, written and replayed offline; time and size stay
bounded, and every decision is equivalent.
"""

import json
import time
import uuid

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from dsgeorref.contexts.job_orchestration.adapters.jobs.bundling import build_bundle_source
from dsgeorref.contexts.job_orchestration.adapters.jobs.replaying import replay_file
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import (
    build_engine,
    resource_profile,
)
from dsgeorref.contexts.job_orchestration.adapters.jobs.signing import verify
from dsgeorref.contexts.job_orchestration.application.jobs.governor import Governor

ACTOR = uuid.uuid4()
STAGES, WAITING = 300, 50


@pytest.mark.scale
def test_epic_104_escala_bundle_and_replay_of_300_stages(service, tmp_path):
    jobs, plans, dsn = service
    other, mine = uuid.uuid4(), uuid.uuid4()
    jobs.create(ACTOR, other, f"wait-{uuid.uuid4().hex}", plans.add(other, units=WAITING),
                "direct")  # fmt: skip
    blind = build_engine(dsn, "blind", governor=Governor(resource_profile(), lambda: None))
    while blind.acquire() is not None:  # defers every stage of the other project
        pass
    job = jobs.create(ACTOR, mine, f"run-{uuid.uuid4().hex}", plans.add(mine, units=STAGES),
                      "direct")  # fmt: skip
    engine = build_engine(dsn, "scale")
    done = 0
    while done < STAGES:
        lease = engine.acquire()
        assert lease is not None
        if str(lease.job_id) == str(job["id"]):
            done += 1
        engine.succeed(lease, f"artifacts://{lease.unit_id}")
    private = Ed25519PrivateKey.generate()
    key = tmp_path / "signing.pem"
    key.write_bytes(
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    source = build_bundle_source(dsn, {"DSGEOREF_BUNDLE_SIGNING_KEY": str(key)})
    started = time.monotonic()
    document = source(job["id"])
    built = time.monotonic() - started
    text = json.dumps(document)
    assert verify(document, private.public_key())
    assert len(document["snapshots"]) >= STAGES and not document["limits"]["truncated"]
    seen = [
        len(s["input"]["view"]["waiting"]) for s in document["snapshots"] if "view" in s["input"]
    ]
    assert max(seen) > 0  # the other project's stages are in the views, pseudonymized
    print(f"waiting per view: max {max(seen)}, mean {sum(seen) / len(seen):.1f}")
    assert built < 20 and len(text) < 32 * 1024**2, (built, len(text))
    path = tmp_path / "bundle.json"
    path.write_text(text)
    started = time.monotonic()
    report, code = replay_file(path)
    replayed = time.monotonic() - started
    assert (code, report["counts"]["equivalent"]) == (0, len(document["snapshots"]))
    assert replayed < 60, replayed
    print(f"bundle: {len(text) / 1024:.0f} KiB in {built:.2f}s; replay in {replayed:.2f}s")
