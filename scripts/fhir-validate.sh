#!/usr/bin/env bash
# Validate every bundle in a folder against nphies-fs with the official HL7 FHIR Validator.
# Usage: scripts/fhir-validate.sh <folder with *.json bundles> [more folders...]
# Needs Java 21 and `make fhir-tools`. Fails if any bundle has an error-level issue.
#
# Terminology: `-tx n/a` keeps the run offline and deterministic. Licensed code lists (ICD-10-AM,
# NPHIES service codes) are fragments in the package; ClaimMend checks code membership against the
# clinic's own lists in code, so the validator is used for structure, profiles and the guide's
# business rules (the BV-* invariants).
set -euo pipefail
cd "$(dirname "$0")/.."
set -a
. ./versions.env
set +a

pkg=".cache/nphies-fs-$NPHIES_PACKAGE_VERSION.tgz"
[ -f "$pkg" ] && [ -f .cache/validator_cli.jar ] || { echo "run 'make fhir-tools' first" >&2; exit 2; }

out=".cache/validation"
mkdir -p "$out"
files=()
for dir in "$@"; do
  while IFS= read -r f; do files+=("$f"); done < <(find "$dir" -name '*.json' | sort)
done
[ "${#files[@]}" -gt 0 ] || { echo "no bundles found in $*" >&2; exit 2; }

java -Xmx3g -jar .cache/validator_cli.jar "${files[@]}" \
  -version 4.0.1 -ig "$pkg" -tx n/a -level warnings \
  -output "$out/outcome.json" >"$out/validator.log" 2>&1 || true

python3 -I scripts/fhir_report.py "$out/outcome.json" "${#files[@]}"
