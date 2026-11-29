"""A worker process that takes a lease, reports it and hangs until it is killed."""

import json
import sys
import time

from dsgeorref.contexts.job_orchestration.adapters.jobs.runtime import build_engine

if __name__ == "__main__":
    lease = build_engine(sys.argv[1], "doomed-worker", lease_seconds=2).acquire()
    print(json.dumps({"unit": str(lease.unit_id), "token": lease.token}), flush=True)
    time.sleep(600)
