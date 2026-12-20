from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
from typing import Any, Iterable
from urllib import error, request

LOINC_MAP: dict[str, tuple[str, str]] = {
    "FVC": ("19868-1", "Forced vital capacity [Volume] Respiratory system by Spirometry"),
    "FEV1": ("20150-9", "FEV1 Respiratory system by Spirometry"),
    "FEV1_FVC": ("19926-5", "FEV1/FVC Respiratory system by Spirometry"),
    "DLCO": ("19842-6", "Carbon monoxide diffusing capacity [Single breath] Respiratory system"),
    "TLC": ("19837-6", "Total lung capacity [Volume] Respiratory system by Plethysmography"),
    "RV": ("19811-1", "Residual volume [Volume] Respiratory system by Plethysmography"),
}

UNIT_MAP: dict[str, tuple[str, str]] = {
    "FVC": ("L", "http://unitsofmeasure.org"),
    "FEV1": ("L", "http://unitsofmeasure.org"),
    "FEV1_FVC": ("%", "http://unitsofmeasure.org"),
    "DLCO": ("mmol/(min.kPa)", "http://unitsofmeasure.org"),
    "TLC": ("L", "http://unitsofmeasure.org"),
    "RV": ("L", "http://unitsofmeasure.org"),
}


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


class InMemoryPftSqlReader:
    def __init__(self, records: list[RawPftRecord] | None = None) -> None:
        self.records = records or []

    def fetch_new_studies(self, since: datetime | None, limit: int = 100) -> Iterable[RawPftRecord]:
        rows = [r for r in self.records if since is None or r.performed_at > since]
        return rows[:limit]


class SqlAlchemyPftReader:
    def __init__(
        self,
        connection_url: str,
        query: str = (
            "SELECT study_id, patient_external_id, performed_at, "
            "fvc_l, fev1_l, fev1_fvc_ratio, dlco_mmol_min_kpa, tlc_l, rv_l, loop_pdf_path "
            "FROM pft_studies_view "
            "WHERE (:since IS NULL OR performed_at > :since) "
            "ORDER BY performed_at ASC"
        ),
    ) -> None:
        self.connection_url = connection_url
        self.query = query
        try:
            from sqlalchemy import create_engine, text

            self._text = text
            self._engine = create_engine(connection_url, future=True)
        except ImportError as exc:
            raise RuntimeError("Install sqlalchemy to use SqlAlchemyPftReader: pip install sqlalchemy") from exc

    def fetch_new_studies(self, since: datetime | None, limit: int = 100) -> Iterable[RawPftRecord]:
        sql = self._text(f"{self.query} LIMIT :limit")
        params: dict[str, Any] = {"since": since, "limit": limit}
        records: list[RawPftRecord] = []

        with self._engine.connect() as conn:
            rows = conn.execute(sql, params).mappings().all()

        for row in rows:
            performed_at = row["performed_at"]
            if isinstance(performed_at, str):
                performed_at = datetime.fromisoformat(performed_at)
            if performed_at.tzinfo is None:
                performed_at = performed_at.replace(tzinfo=timezone.utc)

            records.append(
                RawPftRecord(
                    study_id=str(row["study_id"]),
                    patient_external_id=str(row["patient_external_id"]),
                    performed_at=performed_at,
                    fvc_l=row.get("fvc_l"),
                    fev1_l=row.get("fev1_l"),
                    fev1_fvc_ratio=row.get("fev1_fvc_ratio"),
                    dlco_mmol_min_kpa=row.get("dlco_mmol_min_kpa"),
                    tlc_l=row.get("tlc_l"),
                    rv_l=row.get("rv_l"),
                    loop_pdf_path=row.get("loop_pdf_path"),
                )
            )
        return records


class PftSqlAggregator:
    def __init__(self, device_id: str, vendor: str, database_name: str, reader: Any, artifact_root: Path) -> None:
        self.device_id = device_id
        self.vendor = vendor
        self.database_name = database_name
        self.reader = reader
        self.artifact_root = artifact_root

    def poll_and_normalize(self, last_watermark: datetime | None) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        for row in self.reader.fetch_new_studies(since=last_watermark):
            artifacts: list[dict[str, Any]] = []
            if row.loop_pdf_path:
                pdf_path = Path(row.loop_pdf_path)
                if not pdf_path.is_absolute():
                    pdf_path = self.artifact_root / pdf_path
                artifacts.append(
                    {
                        "kind": "flow_volume_loop_pdf",
                        "path": str(pdf_path),
                        "exists": pdf_path.exists(),
                        "size_bytes": pdf_path.stat().st_size if pdf_path.exists() else None,
                    }
                )
            events.append(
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
                }
            )
        return events


class Hl7v2Orur01Connector:
    def __init__(self, host: str, port: int = 2575, sending_facility: str = "PULMOCARE", timeout_sec: float = 10.0) -> None:
        self.host = host
        self.port = port
        self.sending_facility = sending_facility
        self.timeout_sec = timeout_sec

    @staticmethod
    def build_oru_r01(event: dict[str, Any], sending_facility: str = "PULMOCARE") -> str:
        now_hl7 = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        study_id = str(event.get("external_study_id", "STUDY-000"))
        patient_id = str(event.get("patient_external_id", "UNKNOWN"))
        vendor = str(event.get("vendor", "PFT"))
        msg_id = f"MSG-{study_id}-{now_hl7}"

        segments = [
            f"MSH|^~\\&|{sending_facility}|{vendor}|HIS|HOSPITAL|{now_hl7}||ORU^R01|{msg_id}|P|2.5",
            f"PID|1||{patient_id}^^^MRN||PATIENT^PULMONARY",
            f"OBR|1|{study_id}|{study_id}|PFT^Pulmonary Function Test^LOCAL|||{now_hl7}",
        ]
        idx = 1
        for key, val in (event.get("observations") or {}).items():
            if val is None:
                continue
            loinc_code, loinc_name = LOINC_MAP.get(key, (key, key))
            unit_code, _ = UNIT_MAP.get(key, ("", ""))
            segments.append(f"OBX|{idx}|NM|{loinc_code}^{loinc_name}^LN|{idx}|{val}|{unit_code}|||||F")
            idx += 1
        return "\r".join(segments) + "\r"

    def send_mllp(self, event: dict[str, Any]) -> str:
        payload = self.build_oru_r01(event, sending_facility=self.sending_facility)
        framed = b"\x0b" + payload.encode("utf-8") + b"\x1c\r"
        with socket.create_connection((self.host, self.port), timeout=self.timeout_sec) as sock:
            sock.sendall(framed)
            chunks: list[bytes] = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
                if b"\x1c" in chunk:
                    break
        return b"".join(chunks).decode("utf-8", errors="replace").strip("\x0b\x1c\r ")


class FhirR4Connector:
    def __init__(self, base_url: str, bearer_token: str | None = None, timeout_sec: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.bearer_token = bearer_token
        self.timeout_sec = timeout_sec

    def to_observations(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        patient_ref = f"Patient/{event.get('patient_external_id', 'unknown')}"
        effective_dt = event.get("performed_at") or datetime.now(timezone.utc).isoformat()
        items: list[dict[str, Any]] = []
        for key, val in (event.get("observations") or {}).items():
            if val is None:
                continue
            loinc_code, loinc_display = LOINC_MAP.get(key, (key, key))
            unit_code, unit_system = UNIT_MAP.get(key, ("", "http://unitsofmeasure.org"))
            items.append(
                {
                    "resourceType": "Observation",
                    "status": "final",
                    "code": {
                        "coding": [{"system": "http://loinc.org", "code": loinc_code, "display": loinc_display}],
                        "text": key,
                    },
                    "subject": {"reference": patient_ref},
                    "effectiveDateTime": effective_dt,
                    "valueQuantity": {"value": float(val), "unit": unit_code, "system": unit_system, "code": unit_code},
                }
            )
        return items

    def post_observations(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        headers = {"Content-Type": "application/fhir+json", "Accept": "application/fhir+json"}
        if self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"
        results: list[dict[str, Any]] = []
        for obs in self.to_observations(event):
            req = request.Request(
                url=f"{self.base_url}/Observation",
                data=json.dumps(obs).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with request.urlopen(req, timeout=self.timeout_sec) as resp:
                    results.append(json.loads(resp.read().decode("utf-8")))
            except error.URLError as exc:
                raise RuntimeError(f"FHIR POST failed: {exc}") from exc
        return results
