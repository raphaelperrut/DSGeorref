"""The queue of lots on a disposable PostgreSQL, with a server and scripts that pretend."""

import importlib.util
import sys
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from dsgeorref.contexts.identity_access.domain.local_identity.models import Denied
from dsgeorref.contexts.job_orchestration.adapters.jobs.migration import migrate
from dsgeorref.contexts.job_orchestration.adapters.lots.postgres import PostgresLotUnitOfWork
from dsgeorref.contexts.job_orchestration.application.lots.checking import LotChecks
from dsgeorref.contexts.job_orchestration.application.lots.ports import Server
from dsgeorref.contexts.job_orchestration.application.lots.runner import Runner
from dsgeorref.contexts.job_orchestration.application.lots.service import Lots
from dsgeorref.contexts.job_orchestration.domain.lots.estimate import Times
from dsgeorref.contexts.job_orchestration.domain.lots.model import LotError
from dsgeorref.contexts.job_orchestration.domain.lots.stages import STAGES

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").is_file())
LEGACY = ROOT / "tests/backend/identity_access/local_identity"
if "local_identity_fixtures" not in sys.modules:
    spec = importlib.util.spec_from_file_location("local_identity_fixtures", LEGACY / "conftest.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
database = sys.modules["local_identity_fixtures"].database


class Access:
    """Who may do what: (person, project) -> actions; None is the whole server."""

    def __init__(self):
        self.may, self.asked = {}, []

    def authenticate(self, person):
        return person

    def permitted(self, person, project, actions):
        everywhere = self.may.get((person, None), set())
        return frozenset(set(actions) & (self.may.get((person, project), set()) | everywhere))

    def authorize(self, person, operation, project, *, mutation):
        self.asked.append((operation, project, mutation))
        if operation != "lot_queue:read" and operation not in self.may.get((person, project), ()):
            raise Denied("forbidden")
        return person


class Around:
    def __init__(self, folder):
        self.root, self.emails, self.called = folder, {}, {}
        self.output = folder / "saida"
        self.output.mkdir()

    def server(self):
        return Server({"output": str(self.output)}, self.root, True)

    def entry(self, _person, address):
        if not address.startswith(str(self.root)):
            raise LotError("folder_not_found")
        return str(Path(address).relative_to(self.root))

    def folder(self, _person, entry):
        return self.root / entry

    def region(self, text):
        known = {"Piracanjuba": {"label": "Piracanjuba, GO", "sheets": ["2336"], "others": []}}
        return known.get(text, {"label": text, "sheets": [], "others": ["Santa Luzia, MG"]})

    def space(self, photos, gsd_m, copied):
        self.measured = (photos, gsd_m, copied)
        return {"fits": True, "needed": 9, "stays": 5, "missing": 0, "enough_memory": True}

    def names(self, projects):
        return {p: self.called.get(p, "Projeto") for p in projects}

    def inpe_email(self, person):
        return self.emails.get(person)


class Scripts:
    """A launcher whose lots say what the test tells them to, when it tells them to."""

    def __init__(self):
        self.started, self.cleared, self.positioned, self.delivered = [], [], None, None
        self.arrived = threading.Semaphore(0)
        self.brought, self.dropped, self.slow = [], [], False

    def start(self, lot, server, email):
        run = Run()
        self.started.append((lot, server, email, run))
        self.arrived.release()
        return run

    def clear(self, lot):
        self.cleared.append(lot["id"])

    def bring(self, lot, go_on):
        self.brought.append(lot["id"])
        while self.slow and go_on():
            time.sleep(0.02)
        return None if self.slow else Path(lot["photos_path"])

    def drop(self, lot):
        self.dropped.append(lot["id"])

    def counts(self, _output):
        return self.positioned, self.delivered


class Run:
    pid = 4242

    def __init__(self):
        self.said, self.more, self.code = [], threading.Condition(), None

    def say(self, *lines, code=None):
        with self.more:
            self.said += lines
            self.code = code
            self.more.notify_all()

    def lines(self):
        while True:
            with self.more:
                self.more.wait_for(lambda: self.said or self.code is not None, 20)
                line = self.said.pop(0) if self.said else None
            if line is None:
                return
            yield line

    def poll(self):
        return self.code

    def stop(self):
        self.say(code=-15)


@pytest.fixture
def desk(database, tmp_path):
    migrate(database.replace("postgresql://", "postgresql+psycopg://", 1), "upgrade")

    def empty():
        with psycopg.connect(database) as c:
            c.execute(
                "TRUNCATE jobs.photo_results, jobs.photo_choices, jobs.lot_requests,"
                " jobs.lot_reviews, jobs.lot_origins, jobs.lot_photos,"
                " jobs.lot_results, jobs.lots"
            )

    empty()
    uow, access = PostgresLotUnitOfWork(database), Access()
    around, scripts = Around(tmp_path), Scripts()
    times = Times(dict.fromkeys(STAGES, 100.0), dict.fromkeys(STAGES, 1.0))
    lots = Lots(uow, access, around, {True: times, False: times})
    raphael, ana = uuid.uuid4(), uuid.uuid4()
    project, other = uuid.uuid4(), uuid.uuid4()
    around.called = {project: "Campo Grande", other: "Vale do Araguaia"}
    around.emails = {raphael: "r@exemplo.br", ana: "a@exemplo.br"}
    everything = {"lot:create", "lot:read", "lot:cancel"}
    access.may = {(raphael, project): everything, (ana, other): everything}
    for name in ("fotos", "poucas"):
        (tmp_path / name).mkdir()
    for k in range(5):
        (tmp_path / "fotos" / f"f{k}.TIF").write_bytes(b"x")
    (tmp_path / "fotos/leia.txt").write_text("x")
    (tmp_path / "poucas/uma.tif").write_bytes(b"x")

    def create(person=raphael, into=project, name="Lote 1", key=None, **changed):
        given = {"name": name, "folder_entry": "fotos", "gsd_m": 2.54, "decade": 1960,
                 "photo_type": "ast10"} | changed  # fmt: skip
        return lots.create(person, into, key or uuid.uuid4().hex, given)

    made = SimpleNamespace(
        lots=lots, checks=LotChecks(uow, access, around),
        uow=uow, access=access, around=around, scripts=scripts, create=create,
        raphael=raphael, ana=ana, project=project, other=other, dsn=database, runners=[],
    )  # fmt: skip

    def runner():
        found = Runner(uow, around, scripts, pause_s=0.05, write_every_s=0.0)
        made.runners.append(found)
        found.start()
        return found

    made.runner = runner
    yield made
    for one in made.runners:
        one.stop()
    empty()
