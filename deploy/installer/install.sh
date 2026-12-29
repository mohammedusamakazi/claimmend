#!/usr/bin/env bash
# Installs ClaimMend on one Linux or macOS server in the clinic (local model, no cloud).
#   ./deploy/installer/install.sh              # clinic install
#   ./deploy/installer/install.sh --demo       # synthetic clinic with three weeks of work, small model
# Needs: Docker Engine 24+ with Compose v2. Checks the machine first and stops with a clear message.
set -euo pipefail
cd "$(dirname "$0")/../.."

DEMO=false
[[ "${1:-}" == "--demo" ]] && DEMO=true

say()  { printf '\033[1m==> %s\033[0m\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

say "Checking this machine"
command -v docker >/dev/null || fail "Docker is not installed. Install Docker Engine or Docker Desktop first."
docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 is missing (docker compose version)."
docker info >/dev/null 2>&1 || fail "Docker is installed but not running, or this user cannot use it."

if [[ "$(uname)" == "Darwin" ]]; then
  mem_gb=$(( $(sysctl -n hw.memsize) / 1024 / 1024 / 1024 ))
  free_gb=$(df -g . | awk 'NR==2 {print $4}')
  fdesetup status 2>/dev/null | grep -q "On" || warn "FileVault disk encryption is off. Turn it on: patient data is stored on this disk."
else
  mem_gb=$(( $(awk '/MemTotal/ {print $2}' /proc/meminfo) / 1024 / 1024 ))
  free_gb=$(df -BG --output=avail . | tail -1 | tr -dc '0-9')
  lsblk -o TYPE 2>/dev/null | grep -q crypt || warn "No encrypted disk found. Use full-disk encryption: patient data is stored on this disk."
fi
cpus=$(getconf _NPROCESSORS_ONLN)
echo "    memory ${mem_gb} GB, CPUs ${cpus}, free disk ${free_gb} GB"

set -a; source versions.env; set +a
if $DEMO; then
  TEXT_MODEL=$CI_TEXT_MODEL; need_mem=8; need_disk=10
else
  TEXT_MODEL=$CLINIC_TEXT_MODEL; need_mem=16; need_disk=30
fi
(( mem_gb >= need_mem )) || fail "Needs at least ${need_mem} GB of memory for ${TEXT_MODEL}."
(( free_gb >= need_disk )) || fail "Needs at least ${need_disk} GB of free disk."

if $DEMO; then
  say "Demo mode: deploy/compose/demo.env (synthetic clinic, simulated insurers)"
  cp deploy/compose/demo.env .env
else
  if [[ ! -f .env ]]; then
    say "Creating .env with random secrets"
    cp .env.example .env
    rand() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c "$1"; }
    sed -i.bak -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(rand 32)|" \
               -e "s|^CLAIMMEND_SESSION_SECRET=.*|CLAIMMEND_SESSION_SECRET=$(rand 48)|" \
               -e "s|^CLAIMMEND_OWNER_PASSWORD=.*|CLAIMMEND_OWNER_PASSWORD=$(rand 16)|" .env
    mv .env.bak "${TMPDIR:-/tmp}/claimmend-env.bak.$$"
    chmod 600 .env
    echo "    Set the clinic profile and the HIS connection in .env, then run this script again."
    echo "    The first owner password is in .env (CLAIMMEND_OWNER_PASSWORD); change it after signing in."
    exit 0
  fi
fi
grep -v '^CLAIMMEND_TEXT_MODEL=' .env > .env.new && mv .env.new .env
echo "CLAIMMEND_TEXT_MODEL=${TEXT_MODEL}" >> .env
chmod 600 .env

compose=(docker compose --env-file versions.env --env-file .env -f deploy/compose/compose.yaml)
say "Building and starting"
"${compose[@]}" up -d --build postgres ollama
say "Downloading the local model ${TEXT_MODEL} (first time only)"
"${compose[@]}" run --rm models
"${compose[@]}" up -d --build --wait
if $DEMO; then
  say "Playing three weeks of synthetic clinic work into the demo"
  "${compose[@]}" exec -T app python -m simulator.seed || echo "    (already seeded)"
fi
say "Ready: open http://localhost:8000"
$DEMO && echo "    Sign in as owner, billing or coder; the password for all three is demo-owner-password"
exit 0
