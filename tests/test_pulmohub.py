from datetime import datetime, timezone
from pathlib import Path

from backend.pulmohub.api.main import seed_devices
from backend.pulmohub.connectors.pft_connectors import (
    FhirR4Connector,
    Hl7v2Orur01Connector,
    InMemoryPftSqlReader,
    PftSqlAggregator,
    RawPftRecord,
)


def test_pulmonary_device_list_contains_requested_systems() -> None:
    devices = seed_devices()
    names = {d.display_name for d in devices.values()}
    assert "MGC AscentConnect" in names
    assert "Vyaire SentrySuite" in names
    assert "MGC Diagnostics BodyBox" in names
    assert "Medisoft HypAir #1" in names
    assert "Medisoft HypAir #2" in names
    assert "Medisoft HypAir #3" in names


def test_sql_aggregator_hl7_and_fhir_builders(tmp_path: Path) -> None:
    pdf_file = tmp_path / "flow_volume.pdf"
    pdf_file.write_bytes(b"%PDF-1.4 mock loop")

    reader = InMemoryPftSqlReader(
        records=[
            RawPftRecord(
                study_id="PFT-900",
                patient_external_id="MRN-509210",
                performed_at=datetime(2026, 12, 16, 9, 15, tzinfo=timezone.utc),
                fvc_l=3.12,
                fev1_l=1.64,
                fev1_fvc_ratio=0.53,
                dlco_mmol_min_kpa=5.8,
                loop_pdf_path=str(pdf_file),
            )
        ]
    )
    agg = PftSqlAggregator(
        device_id="DEV-MGC-ASCENT",
        vendor="MGC Diagnostics",
        database_name="Ascent",
        reader=reader,
        artifact_root=tmp_path,
    )
    events = agg.poll_and_normalize(last_watermark=None)
    assert len(events) == 1
    assert events[0]["artifacts"][0]["exists"] is True

    hl7_msg = Hl7v2Orur01Connector.build_oru_r01(events[0])
    assert "ORU^R01" in hl7_msg
    assert "20150-9" in hl7_msg

    fhir_obs = FhirR4Connector("http://localhost:8080/fhir").to_observations(events[0])
    assert len(fhir_obs) == 4
    assert fhir_obs[0]["resourceType"] == "Observation"
