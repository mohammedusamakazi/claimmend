#!/usr/bin/env bash
# Encrypted database backup: backups/claimmend-<date-time>.dump.enc
# The dump holds patient notes and claims, so it is never written unencrypted. The passphrase comes
# from CLAIMMEND_BACKUP_PASSPHRASE (in .env); keep a copy of it away from the server.
set -euo pipefail
if [ -z "${CLAIMMEND_BACKUP_PASSPHRASE:-}" ] && [ -f .env ]; then
  CLAIMMEND_BACKUP_PASSPHRASE=$(sed -n 's/^CLAIMMEND_BACKUP_PASSPHRASE=//p' .env | tail -1)
fi
: "${CLAIMMEND_BACKUP_PASSPHRASE:?set CLAIMMEND_BACKUP_PASSPHRASE in .env first}"
export CLAIMMEND_BACKUP_PASSPHRASE
COMPOSE=${COMPOSE:-docker compose --env-file versions.env --env-file .env -f deploy/compose/compose.yaml}
mkdir -p backups
umask 077
out="backups/claimmend-$(date +%Y%m%d-%H%M%S).dump.enc"
$COMPOSE exec -T postgres pg_dump -U claimmend --format=custom claimmend \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass env:CLAIMMEND_BACKUP_PASSPHRASE -out "$out.part"
mv "$out.part" "$out"
# Prove the file decrypts and is a readable dump before calling it a backup.
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -pass env:CLAIMMEND_BACKUP_PASSPHRASE -in "$out" \
  | $COMPOSE exec -T postgres pg_restore --list >/dev/null
echo "backup written and checked: $out"
