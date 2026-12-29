#!/usr/bin/env bash
# Download the pinned NPHIES package and the official HL7 FHIR Validator into .cache/,
# and refuse to continue if either checksum differs from versions.env.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a
. ./versions.env
set +a

mkdir -p .cache
fetch() { # url sha256 target
  if [ ! -f "$3" ] || ! echo "$2  $3" | shasum -a 256 -c - >/dev/null 2>&1; then
    curl -fsSL --retry 3 -o "$3.part" "$1"
    mv "$3.part" "$3"
  fi
  echo "$2  $3" | shasum -a 256 -c -
}

fetch "$NPHIES_PACKAGE_URL" "$NPHIES_PACKAGE_SHA256" ".cache/nphies-fs-$NPHIES_PACKAGE_VERSION.tgz"
fetch "https://github.com/hapifhir/org.hl7.fhir.core/releases/download/$FHIR_VALIDATOR_VERSION/validator_cli.jar" \
  "$FHIR_VALIDATOR_SHA256" .cache/validator_cli.jar

target=".cache/nphies-fs-$NPHIES_PACKAGE_VERSION"
mkdir -p "$target"
tar -xzf ".cache/nphies-fs-$NPHIES_PACKAGE_VERSION.tgz" -C "$target"
grep -q "\"version\" : \"$NPHIES_PACKAGE_VERSION\"" "$target/package/package.json"
echo "NPHIES package $NPHIES_PACKAGE_VERSION and HL7 validator $FHIR_VALIDATOR_VERSION ready in .cache/"
