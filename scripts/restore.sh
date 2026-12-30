#!/usr/bin/env bash
# Restore an encrypted backup into an empty database, then verify the audit chain.
#   scripts/restore.sh backups/claimmend-<date-time>.dump.enc
# Refuses to restore over a database that already holds claims: restore on a fresh install
# (`make down`, remove the pgdata volume deliberately, `make up`), never on top of live data.
set -euo pipefail
file=${1:?usage: scripts/restore.sh <backup file>}
if [ -z "${CLAIMMEND_BACKUP_PASSPHRASE:-}" ] && [ -f .env ]; then
  CLAIMMEND_BACKUP_PASSPHRASE=$(sed -n 's/^CLAIMMEND_BACKUP_PASSPHRASE=//p' .env | tail -1)
fi
: "${CLAIMMEND_BACKUP_PASSPHRASE:?set CLAIMMEND_BACKUP_PASSPHRASE in .env first}"
export CLAIMMEND_BACKUP_PASSPHRASE
COMPOSE=${COMPOSE:-docker compose --env-file versions.env --env-file .env -f deploy/compose/compose.yaml}
psql_value() { $COMPOSE exec -T postgres psql -U claimmend -d claimmend -tAc "$1" | tr -d '[:space:]'; }
claims=0
# Two queries: PostgreSQL resolves table names before running a CASE, so one query fails on an empty database.
if [ "$(psql_value "SELECT to_regclass('public.claim_cases') IS NOT NULL")" = "t" ]; then
  claims=$(psql_value "SELECT count(*) FROM claim_cases")
fi
if [ "$claims" != "0" ]; then
  echo "refusing: this database already holds $claims claims; restore into a fresh install" >&2
  exit 1
fi
$COMPOSE stop worker
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass env:CLAIMMEND_BACKUP_PASSPHRASE -in "$file" \
  | $COMPOSE exec -T postgres pg_restore -U claimmend -d claimmend --clean --if-exists --no-owner --exit-on-error
$COMPOSE exec -T app python -m claimmend.migrate upgrade
$COMPOSE exec -T app python -c "
from claimmend import audit
from claimmend.db import session_scope
with session_scope() as s:
    r = audit.verify_chain(s)
    print('audit chain:', 'intact' if r.ok else f'BROKEN at {r.first_bad_id}: {r.reason}', f'({r.checked} entries)')
    raise SystemExit(0 if r.ok else 1)
"
$COMPOSE start worker
echo "restored $file"
