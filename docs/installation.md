# Installation

Choose one path. All of them run the same image; versions are pinned in [`versions.env`](../versions.env).

| Path | For | Time |
|---|---|---|
| [A. Try the demo](#a-try-the-demo) | Anyone evaluating ClaimMend; synthetic clinic, no real data | 15–20 minutes, mostly the model download |
| [B. Clinic server](#b-clinic-server-docker-compose) | A clinic or billing office with one server | About an hour, then [setup](setup.md) |
| [C. Kubernetes](#c-kubernetes-helm) | A billing firm or group hosting several clinics, one release each | About an hour with an existing cluster |
| [D. AWS VM](#d-aws-vm-terraform) | A clinic without a server, in its own cloud account | About an hour |

## Requirements
| | Demo | Clinic server |
|---|---|---|
| OS | Linux or macOS | Linux (Ubuntu 24.04 LTS recommended) |
| Docker | Engine 24+ with Compose v2 | Engine 24+ with Compose v2 |
| Memory | 8 GB | 16 GB (32 GB recommended) |
| CPU | 4 cores | 8 cores; a GPU reads narrative notes faster |
| Disk | 10 GB free | 30 GB free, full-disk encryption on |
| Network | Internet once, for images and the model | Reach to the HIS (folder share or FHIR endpoint); internet for the first model download and optional WhatsApp or e-mail |

The installer checks Docker, memory and free disk and stops with a clear message if one falls short; it warns if the disk is not encrypted.

## A. Try the demo
```bash
git clone https://github.com/mohammedusamakazi/claimmend.git
cd claimmend
make demo
```
`make demo` runs `deploy/installer/install.sh --demo`, which:
1. checks the machine;
2. copies `deploy/compose/demo.env` to `.env` (throwaway demo values);
3. builds the image and starts PostgreSQL and Ollama;
4. pulls the small model (`qwen3:1.7b`);
5. starts the app and worker and waits until they are healthy;
6. plays three weeks of synthetic clinic work into the database, leaving the last days unworked.

Open **http://localhost:8000** and sign in:

| User | Password | Sees |
|---|---|---|
| `billing` | `demo-owner-password` | Queues, approvals, case detail |
| `coder` | `demo-owner-password` | The same, plus code-change approvals |
| `owner` | `demo-owner-password` | Everything, plus reports, learned rules, settings, users |

Compare a month with and without ClaimMend: `make demo-month`. Stop with `make down`.

## B. Clinic server (Docker Compose)
```bash
git clone https://github.com/mohammedusamakazi/claimmend.git
cd claimmend
git checkout <release tag>     # pin a release in production
make install                   # first run: creates .env with random secrets, then stops
```
Edit `.env` (see [setup](setup.md#1-environment-env)): the clinic profile, the HIS connection and,
optionally, WhatsApp or e-mail. Then run the installer again:
```bash
make install                   # second run: builds, pulls qwen3:8b, starts, waits until healthy
```
Open http://localhost:8000 on the server and sign in as `owner` with the password in `.env`
(`CLAIMMEND_OWNER_PASSWORD`); change it after the first sign-in.

To reach the app from staff PCs, keep it bound to `127.0.0.1` and put a TLS reverse proxy (Caddy,
nginx or the clinic's existing one) in front of port 8000, or set `CLAIMMEND_BIND` to the server's LAN
address on a trusted network.

**Everyday commands**

| Command | Does |
|---|---|
| `make up` / `make down` | Start or stop (data stays in Docker volumes) |
| `make restart` | Apply changes to `config/` or `.env` |
| `make logs` | Follow app and worker logs |
| `make backup` | Encrypted, checked database backup in `backups/` (set `CLAIMMEND_BACKUP_PASSPHRASE` first) |
| `make restore FILE=...` | Restore a backup into a fresh install and verify the audit chain |
| `make demo-month` | The simulated month comparison |

## C. Kubernetes (Helm)
One release per clinic. Secrets are never put in values:
```bash
kubectl create namespace clinic-a
kubectl -n clinic-a create secret generic claimmend --from-env-file=.env
helm install claimmend deploy/helm/claimmend -n clinic-a \
  --set profile=muk-family --set his.mode=fhir --set his.fhirUrl=https://his.example/fhir
```
The chart runs the app, the worker, PostgreSQL (or set `postgres.enabled=false` and put
`CLAIMMEND_DATABASE_URL` in the Secret for a managed database) and Ollama with the model pulled by an
init container. Network policies let only the app and worker reach PostgreSQL and Ollama. See
[`values.yaml`](../deploy/helm/claimmend/values.yaml) for resources, storage and ingress. The clinic's
config is part of the image: build your own image with your `config/`, or mount it from a ConfigMap.

## D. AWS VM (Terraform)
```bash
aws ssm put-parameter --name /claimmend/env --type SecureString --value file://.env
cd deploy/terraform/aws-vm
terraform init
terraform apply -var region=<region> -var repo_ref=<release tag>
```
Creates one encrypted EC2 instance with no inbound ports, SSM for administration, and daily EBS
snapshots kept 14 days; on first boot it installs Docker, fetches the release and `.env`, and runs the
installer. The region has no default: choose one that meets the clinic's data-residency rules. Open the
app through the `port_forward_command` output or the clinic's VPN. Details:
[deploy/terraform/aws-vm/README.md](../deploy/terraform/aws-vm/README.md).

## Check the installation
| Check | How |
|---|---|
| App is up | `curl -fsS localhost:8000/health` |
| Worker is running | `docker compose ... ps` shows `worker` as healthy (heartbeat in the last 5 minutes) |
| HIS connection | Claims → **Read from HIS**; new cases appear |
| Audit log intact | Settings → **Verify the hash chain** |

## Upgrade
```bash
make backup
git fetch --tags && git checkout <new release tag>
docker compose --env-file versions.env --env-file .env -f deploy/compose/compose.yaml up -d --build
```
Database migrations run once when the app starts (on Kubernetes, in a migration Job).

## Restore a backup
Backups hold patient notes and claims, so `make backup` encrypts them (AES-256, key derived from
`CLAIMMEND_BACKUP_PASSPHRASE`) and checks each file can be read back. Copy them off the server, and
keep the passphrase somewhere other than the server: without it a backup cannot be restored.

```bash
make restore FILE=backups/claimmend-<date-time>.dump.enc
```
The restore refuses a database that already holds claims, so it never lands on top of live data:
restore into a fresh install. It stops the worker, restores, brings the schema up to date, verifies
the audit chain and starts the worker again.

## Troubleshooting
| Symptom | Cause and fix |
|---|---|
| Installer: "Needs at least N GB of memory" | The model needs that memory; use a larger machine or the demo model |
| No cases appear | Check `CLAIMMEND_HIS_MODE` and that the HIS writes into `outbox/claims/`; `make logs` shows `his_poll_failed` with the reason |
| Corrected drafts are not written | The exchange folder must be writable by the container user: `chown -R 10001 <folder>` |
| A claim was skipped | Its payer is not on the allow-list (Skipped payers page); add the payer to the list if it should be processed |
| Note reading is slow | Expected on CPU for narrative notes (about two minutes each with `qwen3:8b`); headed notes need no model call; a GPU helps |
| Sign-in fails for the owner | The owner is created on first start from `CLAIMMEND_OWNER_PASSWORD`; set it before the first start |
