"""HL7 v2.x parser (ADT, ORM, ORU) and ACK builder (API-003, DI-006)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from .base import Adapter, AdapterError, ParsedObs, ParsedStudy, parse_date, register

_ESC = {"F": "|", "S": "^", "T": "&", "R": "~", "E": "\\"}


def unescape(s: str) -> str:
    return re.sub(r"\\([FSTRE])\\", lambda m: _ESC[m.group(1)], s)


def escape(s: str) -> str:
    return (s.replace("\\", "\\E\\").replace("|", "\\F\\").replace("^", "\\S\\")
             .replace("&", "\\T\\").replace("~", "\\R\\"))


@dataclass
class Segment:
    name: str
    fields: list[str]

    def f(self, n: int, comp: int = 0, default: str = "") -> str:
        """1-based field number, optional 1-based component (0 = whole field)."""
        idx = n - 1
        if self.name == "MSH":
            idx = n - 1  # MSH-1 is the separator; fields[0]='MSH', fields[1]=MSH-2 -> shift handled at parse
        if idx >= len(self.fields):
            return default
        val = self.fields[idx]
        val = val.split("~")[0]
        if comp:
            parts = val.split("^")
            return unescape(parts[comp - 1]) if comp - 1 < len(parts) else default
        return unescape(val)


@dataclass
class HL7Message:
    segments: list[Segment] = field(default_factory=list)
    raw: str = ""

    def seg(self, name: str) -> Optional[Segment]:
        return next((s for s in self.segments if s.name == name), None)

    def all(self, name: str) -> list[Segment]:
        return [s for s in self.segments if s.name == name]

    @property
    def type(self) -> str:
        msh = self.seg("MSH")
        return msh.f(9) if msh else ""

    @property
    def control_id(self) -> str:
        msh = self.seg("MSH")
        return msh.f(10) if msh else ""


def parse_message(data: bytes | str) -> HL7Message:
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
    text = text.strip("\x0b\x1c\r\n \t")
    if not text.startswith("MSH"):
        raise AdapterError("not an HL7 v2 message (no MSH)")
    msg = HL7Message(raw=text)
    for line in re.split(r"\r\n|\r|\n", text):
        if not line:
            continue
        parts = line.split("|")
        name = parts[0]
        if name == "MSH":
            # make MSH-n == fields[n-1]: MSH-1 is the field separator itself
            parts = ["MSH", "|"] + parts[1:]
            msg.segments.append(Segment("MSH", parts[1:]))
        else:
            msg.segments.append(Segment(name, parts[1:]))
    return msg


def parse_ts(value: str, default_offset_min: int = 0) -> tuple[Optional[datetime], int]:
    """HL7 timestamp -> (naive local time, offset minutes)."""
    m = re.match(r"^(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?(?:\.\d+)?([+-]\d{4})?$", value.strip())
    if not m:
        return None, default_offset_min
    y, mo, d, h, mi, s, tz = m.groups()
    dt = datetime(int(y), int(mo or 1), int(d or 1), int(h or 0), int(mi or 0), int(s or 0))
    off = default_offset_min
    if tz:
        sign = 1 if tz[0] == "+" else -1
        off = sign * (int(tz[1:3]) * 60 + int(tz[3:5]))
    return dt, off


def _sex(code: str) -> str:
    return {"M": "male", "F": "female", "O": "other"}.get(code.upper(), "unknown")


def patient_from_pid(pid: Segment) -> dict:
    return {
        "mrn": pid.f(3, 1) or None,
        "family": pid.f(5, 1),
        "given": pid.f(5, 2),
        "birth_date": parse_date(pid.f(7)),
        "sex": _sex(pid.f(8)),
    }


def build_ack(msg: HL7Message, code: str = "AA", text: str = "") -> str:
    msh = msg.seg("MSH")
    now = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    sending_app = msh.f(3) if msh else ""
    sending_fac = msh.f(4) if msh else ""
    return (f"MSH|^~\\&|PULMOHUB|HOSPITAL|{sending_app}|{sending_fac}|{now}||ACK|{msg.control_id}|P|2.5.1\r"
            f"MSA|{code}|{msg.control_id}|{escape(text)}\r")


class HL7Adapter(Adapter):
    name = "hl7v2"
    modalities = ["ABG", "PFT", "FENO", "POCT"]

    def sniff(self, data: bytes) -> bool:
        return data.lstrip(b"\x0b \r\n").startswith(b"MSH|")

    def parse(self, data: bytes, **ctx) -> list[ParsedStudy]:
        msg = parse_message(data)
        if not msg.type.startswith("ORU"):
            raise AdapterError(f"hl7v2 adapter parses ORU results, got {msg.type!r}")
        pid = msg.seg("PID")
        if pid is None:
            raise AdapterError("ORU without PID")
        patient = patient_from_pid(pid)
        default_off = int(ctx.get("tz_offset_min", 0))
        studies: list[ParsedStudy] = []
        cur: Optional[ParsedStudy] = None
        msh = msg.seg("MSH")
        for seg in msg.segments:
            if seg.name == "OBR":
                when, off = parse_ts(seg.f(7), default_off)
                svc = seg.f(4, 2) or seg.f(4, 1)
                cur = ParsedStudy(
                    adapter=self.name, modality=_modality_from_service(seg.f(4, 1), svc),
                    patient=dict(patient), accession=seg.f(3, 1) or seg.f(2, 1) or None,
                    device_serial=ctx.get("device_serial") or (msh.f(4) if msh else None),
                    device_model=msh.f(3) if msh else None,
                    acquired_local=when, tz_offset_min=off,
                    meta={"control_id": msg.control_id, "result_status": seg.f(25), "service": svc},
                )
                studies.append(cur)
            elif seg.name == "OBX" and cur is not None:
                vtype = seg.f(2)
                raw_val = seg.f(5)
                num: Optional[float] = None
                text: Optional[str] = None
                if vtype in ("NM", "SN") or _isnum(raw_val):
                    try:
                        num = float(raw_val.replace("^", "").lstrip("=")) if raw_val else None
                    except ValueError:
                        text = raw_val
                else:
                    text = raw_val
                when, _ = parse_ts(seg.f(14), cur.tz_offset_min)
                cur.observations.append(ParsedObs(
                    local_code=seg.f(3, 1), name=seg.f(3, 2), value=num, text=text,
                    unit=seg.f(6, 1), code_system="http://loinc.org" if seg.f(3, 3).upper() in ("LN", "LOINC") else "",
                    code=seg.f(3, 1) if seg.f(3, 3).upper() in ("LN", "LOINC") else "",
                    effective_local=when or cur.acquired_local, flags=seg.f(8), reference=seg.f(7),
                ))
        if not studies:
            raise AdapterError("ORU without OBR")
        return studies


def _isnum(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


def _modality_from_service(code: str, text: str) -> str:
    t = f"{code} {text}".lower()
    if any(k in t for k in ("blood gas", "abg", "po2", "pco2")):
        return "ABG"
    if any(k in t for k in ("spiro", "pft", "dlco", "pleth", "lung function")):
        return "PFT"
    if "feno" in t or "nitric" in t:
        return "FENO"
    return "OTHER"


register(HL7Adapter())
