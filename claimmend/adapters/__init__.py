"""HIS adapters. Pick one with CLAIMMEND_HIS_MODE: folder (default), fhir or csv."""

from __future__ import annotations

from claimmend.adapters.base import HisAdapter
from claimmend.config import Settings

# One FHIR client per process and endpoint: its HTTP connections are reused, never leaked.
_FHIR: dict[tuple[str, str], HisAdapter] = {}


def build_adapter(settings: Settings) -> HisAdapter:
    if settings.his_mode == "fhir":
        from claimmend.adapters.fhir_rest import FhirRestAdapter

        token = settings.his_fhir_token.get_secret_value()
        key = (settings.his_fhir_url, token)
        if key not in _FHIR:
            _FHIR[key] = FhirRestAdapter(
                settings.his_fhir_url,
                token,
                settings.his_staging,
                note_types=frozenset(settings.his_note_types),
            )
        return _FHIR[key]
    if settings.his_mode == "csv":
        from claimmend.adapters.csv_pdf import CsvPdfAdapter

        return CsvPdfAdapter(settings.his_inbox, settings.his_staging, settings.config_dir)
    from claimmend.adapters.folder import FolderAdapter

    return FolderAdapter(settings.his_inbox, settings.his_staging)
