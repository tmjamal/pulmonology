from datetime import datetime, timezone
from pathlib import Path

from cardiohub.edge_gateway.adapters.pft_sql_aggregator import (
    InMemorySampleSqlReader,
    PftSqlAggregatorAdapter,
    RawPftRecord,
)
from cardiohub.edge_gateway.pulmonary_catalog import default_pulmonary_devices


def test_default_pulmonary_devices_includes_requested_pft_systems() -> None:
    devices = default_pulmonary_devices()
    names = {d.display_name for d in devices}
    assert "MGC AscentConnect" in names
    assert "Vyaire SentrySuite" in names
    assert "MGC Diagnostics BodyBox" in names
    assert "Medisoft HypAir #1" in names
    assert "Medisoft HypAir #2" in names
    assert "Medisoft HypAir #3" in names


def test_pft_sql_aggregator_normalizes_metrics_and_pdf(tmp_path: Path) -> None:
    pdf_file = tmp_path / "loop_001.pdf"
    pdf_file.write_bytes(b"%PDF-1.4 sample flow volume loop")

    reader = InMemorySampleSqlReader(
        records=[
            RawPftRecord(
                study_id="STY-001",
                patient_external_id="MRN-884120",
                performed_at=datetime(2026, 12, 15, 10, 30, tzinfo=timezone.utc),
                fvc_l=2.95,
                fev1_l=1.82,
                fev1_fvc_ratio=0.62,
                dlco_mmol_min_kpa=7.1,
                loop_pdf_path=str(pdf_file),
            )
        ]
    )
    adapter = PftSqlAggregatorAdapter(
        device_id="DEV-PULM-MGC-ASCENT",
        vendor="MGC Diagnostics",
        database_name="Ascent",
        sql_reader=reader,
        artifact_root=tmp_path,
    )
    events = adapter.poll_and_normalize(last_watermark=None)
    assert len(events) == 1
    assert events[0]["observations"]["FEV1"] == 1.82
    assert events[0]["artifacts"][0]["exists"] is True
