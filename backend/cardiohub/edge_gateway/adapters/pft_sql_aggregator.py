from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Protocol


@dataclass
class RawPftRecord:
    study_id: str
    patient_external_id: str
    performed_at: datetime
    fvc_l: float | None = None
    fev1_l: float | None = None
    fev1_fvc_ratio: float | None = None
    dlco_mmol_min_kpa: float | None = None
    tlc_l: float | None = None
    rv_l: float | None = None
    loop_pdf_path: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)


class SqlReader(Protocol):
    def fetch_new_studies(self, since: datetime | None, limit: int = 100) -> Iterable[RawPftRecord]:
        ...


class InMemorySampleSqlReader:
    """Sample reader for local testing and demo polling."""

    def __init__(self, records: list[RawPftRecord] | None = None) -> None:
        self.records = records or []

    def fetch_new_studies(self, since: datetime | None, limit: int = 100) -> Iterable[RawPftRecord]:
        filtered = [
            r for r in self.records if since is None or r.performed_at > since
        ]
        return filtered[:limit]


class PftSqlAggregatorAdapter:
    """
    Polls PFT vendor databases (e.g., MGC AscentConnect / Ascent,
    Medisoft HypAir / ExpAir, Vyaire SentrySuite) for discrete PFT values
    and flow-volume loop PDFs.
    """

    def __init__(
        self,
        device_id: str,
        vendor: str,
        database_name: str,
        sql_reader: SqlReader,
        artifact_root: Path,
    ) -> None:
        self.device_id = device_id
        self.vendor = vendor
        self.database_name = database_name
        self.sql_reader = sql_reader
        self.artifact_root = artifact_root

    def poll_and_normalize(self, last_watermark: datetime | None) -> list[dict]:
        normalized_events: list[dict] = []

        for row in self.sql_reader.fetch_new_studies(since=last_watermark):
            artifacts: list[dict] = []
            if row.loop_pdf_path:
                pdf_file = Path(row.loop_pdf_path)
                if not pdf_file.is_absolute():
                    pdf_file = self.artifact_root / pdf_file
                artifacts.append(
                    {
                        "kind": "flow_volume_loop_pdf",
                        "source_path": str(pdf_file),
                        "exists": pdf_file.exists(),
                        "size_bytes": pdf_file.stat().st_size if pdf_file.exists() else None,
                    }
                )

            normalized_events.append(
                {
                    "event_type": "pulmonary.pft.ingested",
                    "ingested_at": datetime.now(timezone.utc).isoformat(),
                    "device_id": self.device_id,
                    "vendor": self.vendor,
                    "database_name": self.database_name,
                    "external_study_id": row.study_id,
                    "patient_external_id": row.patient_external_id,
                    "performed_at": row.performed_at.isoformat(),
                    "observations": {
                        "FVC": row.fvc_l,
                        "FEV1": row.fev1_l,
                        "FEV1_FVC": row.fev1_fvc_ratio,
                        "DLCO": row.dlco_mmol_min_kpa,
                        "TLC": row.tlc_l,
                        "RV": row.rv_l,
                    },
                    "artifacts": artifacts,
                    "hl7_mapping_target": "ORU^R01",
                }
            )

        return normalized_events
