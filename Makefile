# Every command a user or CI needs, one per line. Versions come from versions.env.
include versions.env
export

COMPOSE = docker compose --env-file versions.env --env-file .env -f deploy/compose/compose.yaml
PY_DIRS = claimmend synth simulator evals tests scripts migrations demo

.PHONY: help install demo demo-month up restart backup restore down logs lint typecheck test test-db fhir-tools \
        fhir-validate synth evals evals-rules web-test e2e helm-lint tf-validate diagrams diagrams-sync

help:            ## List the commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

install:         ## Clinic install (checks the machine, creates .env, pulls the model)
	./deploy/installer/install.sh

demo:            ## Full demo with the simulated HIS and insurers (small model)
	./deploy/installer/install.sh --demo

demo-month:      ## Play a simulated month with and without ClaimMend and compare (in the app container)
	$(COMPOSE) exec -T app python -m simulator.month --out /tmp/month

up:              ## Start the clinic stack
	$(COMPOSE) up -d
restart:         ## Restart app and worker (after editing config/ or .env)
	$(COMPOSE) up -d --force-recreate app worker
down:            ## Stop (data is kept in Docker volumes)
	$(COMPOSE) down
backup:          ## Encrypted, checked database backup in backups/ (needs CLAIMMEND_BACKUP_PASSPHRASE)
	COMPOSE="$(COMPOSE)" scripts/backup.sh
restore:         ## Restore a backup into a fresh install: make restore FILE=backups/<file>.dump.enc
	COMPOSE="$(COMPOSE)" scripts/restore.sh "$(FILE)"
logs:            ## Follow app and worker logs
	$(COMPOSE) logs -f app worker

lint:            ## Ruff
	ruff check $(PY_DIRS) && ruff format --check $(PY_DIRS)
typecheck:       ## mypy
	mypy
test:            ## Unit tests (no database, no model, no validator)
	pytest -m "not db and not fhir" --cov=claimmend --cov-report=term-missing
test-db:         ## Database tests (needs CLAIMMEND_DATABASE_URL and `alembic upgrade head`)
	pytest -m db

fhir-tools:      ## Download the pinned NPHIES package and HL7 validator (checksums verified)
	./scripts/fhir-tools.sh
fhir-validate:   ## Validate generated bundles against nphies-fs with the HL7 validator
	python -m synth.fhir_fixtures --out data/fhir && ./scripts/fhir-validate.sh data/fhir/claims data/fhir/responses data/fhir/drafts

synth:           ## Generate the synthetic clinics, claims and notes used by evals and the demo
	python -m synth.export --out data/synth --count 300
evals:           ## All evals with the CI model (needs Ollama on CLAIMMEND_OLLAMA_URL)
	python -m evals.run --profile ci
evals-rules:     ## Model-free evals only (rules, payer allow-list, triage)
	python -m evals.run --profile rules

web-test:        ## Web unit tests and type check
	cd web && npm ci && npm test
e2e:             ## Browser tests against the running demo
	cd web && npx playwright test

helm-lint:       ## Lint and render the Helm chart
	helm lint deploy/helm/claimmend && helm template t deploy/helm/claimmend >/dev/null
tf-validate:     ## Validate the Terraform module
	cd deploy/terraform/aws-vm && terraform init -backend=false && terraform validate

diagrams:        ## Render docs/diagrams/*.mmd to SVG
	for f in docs/diagrams/*.mmd; do npx -y @mermaid-js/mermaid-cli@11.17.1 -i $$f -o $${f%.mmd}.svg \
	  -c docs/diagrams/mermaid.config.json -p docs/diagrams/puppeteer.config.json -b transparent; done
diagrams-sync:   ## Copy docs/diagrams/*.mmd into README.md and docs/*.md (between diagram markers)
	python scripts/sync_diagrams.py
