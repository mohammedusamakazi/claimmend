"""HIS adapters. Pick one with CLAIMMEND_HIS_MODE: folder (default), fhir or csv."""

from __future__ import annotations

from claimmend.adapters.base import HisAdapter
from claimmend.config import Settings


def build_adapter(settings: Settings) -> HisAdapter:
    if settings.his_mode == "fhir":
        from claimmend.adapters.fhir_rest import FhirRestAdapter

        return FhirRestAdapter(
            settings.his_fhir_url,
            settings.his_fhir_token.get_secret_value(),
            settings.his_staging,
            note_types=frozenset(settings.his_note_types),
        )
    if settings.his_mode == "csv":
        from claimmend.adapters.csv_pdf import CsvPdfAdapter

        return CsvPdfAdapter(settings.his_inbox, settings.his_staging, settings.config_dir)
    from claimmend.adapters.folder import FolderAdapter

    return FolderAdapter(settings.his_inbox, settings.his_staging)
