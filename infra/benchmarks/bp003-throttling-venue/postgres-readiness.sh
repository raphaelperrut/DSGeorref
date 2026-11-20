#!/bin/sh
set -eu
export PATH=/usr/lib/postgresql/18/bin:/usr/bin:/bin
export PGDATA=/var/lib/postgresql/data/venue
test "$(cat "$PGDATA/PG_VERSION")" = 18
exec postgres -D "$PGDATA" -c listen_addresses=127.0.0.1 -c unix_socket_directories=/tmp -c fsync=on -c synchronous_commit=on -c full_page_writes=on
