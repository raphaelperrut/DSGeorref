"""A worker that runs one supervised stuck stage and is then killed outright (SIGKILL).

argv: dsn, registry directory. The stage writes its pid to $SUPERVISION_PIDFILE.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import supervised_handlers
from dsgeorref.contexts.job_orchestration.adapters.jobs.registry import Registry
from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine
from dsgeorref.contexts.job_orchestration.adapters.jobs.supervisor import (
    ProcessSupervisor,
)
from dsgeorref.contexts.job_orchestration.application.jobs.runner import Runner
from dsgeorref.contexts.job_orchestration.domain.jobs.supervision import (
    SupervisionProfile,
)

if __name__ == "__main__":
    profile = SupervisionProfile.load(
        {
            "heartbeat_seconds": 1,
            "memory_sample_seconds": 1,
            "process_defaults": {"wall_clock_seconds": 600, "grace_seconds": 1},
            "kinds": {"classic.match": {"mode": "process"}},
        }
    )
    supervisor = ProcessSupervisor(profile, Registry(Path(sys.argv[2])))
    engine = build_engine(sys.argv[1], "doomed-worker")
    Runner(engine, {"classic.match": supervised_handlers.stuck}, supervisor).run_once()
