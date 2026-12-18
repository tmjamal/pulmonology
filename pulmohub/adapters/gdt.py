"""GDT (Geraetedatentransfer) result-file adapter (DI-015).

Line format: LLL FFFF content, where LLL is the total line length including the 3+4 prefix
and the CRLF. Field IDs used: 8000 record type, 3000 patient id, 3101 family, 3102 given,
3103 birth date (DDMMYYYY), 3110 sex (1 male, 2 female), 3622 height cm, 3623 weight kg,
6200 exam date (DDMMYYYY), 6201 exam time (HHMMSS), 8410 test id, 8411 test name,
8420 result value, 8421 unit, 8402 test kind, 8315/8316 sender/receiver ids.
"""
from __future__ import annotations

from datetime import datetime

from .base import Adapter, AdapterError, ParsedObs, ParsedStudy, parse_date, register


class GDTAdapter(Adapter):
    name = "gdt"
    modalities = ["PFT"]

    def sniff(self, data: bytes) -> bool:
        head = data[:20].decode("latin-1", "replace")
        return len(head) >= 7 and head[:3].isdigit() and head[3:7] == "8000"

    def parse(self, data: bytes, **ctx) -> list[ParsedStudy]:
        text = data.decode("latin-1")
        lines = [ln for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln]
        study = ParsedStudy(adapter=self.name, modality="PFT", device_serial=ctx.get("device_serial"))
        pat: dict = {}
        d6200 = t6201 = ""
        cur_id = cur_name = ""
        for ln in lines:
            if len(ln) < 7 or not ln[:3].isdigit():
                raise AdapterError(f"bad GDT line: {ln[:30]!r}")
            fid, val = ln[3:7], ln[7:].strip()
            if fid == "3000":
                pat["mrn"] = val
            elif fid == "3101":
                pat["family"] = val
            elif fid == "3102":
                pat["given"] = val
            elif fid == "3103":
                pat["birth_date"] = parse_date(val)
            elif fid == "3110":
                pat["sex"] = {"1": "male", "2": "female"}.get(val, "unknown")
            elif fid == "3622":
                pat["height_cm"] = _num(val)
            elif fid == "3623":
                pat["weight_kg"] = _num(val)
            elif fid == "6200":
                d6200 = val
            elif fid == "6201":
                t6201 = val
            elif fid == "8315":
                study.device_model = val
            elif fid == "8410":
                cur_id = val
            elif fid == "8411":
                cur_name = val
            elif fid == "8420":
                num = _num(val)
                study.observations.append(ParsedObs(
                    local_code=cur_id or cur_name, name=cur_name, value=num,
                    text=None if num is not None else val))
            elif fid == "8421" and study.observations:
                study.observations[-1].unit = val
        if not pat or not study.observations:
            raise AdapterError("GDT file has no patient or no results")
        study.patient = pat
        if d6200:
            try:
                study.acquired_local = datetime.strptime(d6200 + (t6201 or "000000"), "%d%m%Y%H%M%S")
            except ValueError:
                pass
        return [study]


def _num(s: str):
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return None


def build_gdt(fields: list[tuple[str, str]]) -> bytes:
    """Test helper and exporter: build a GDT file from (field id, value) pairs."""
    out = []
    for fid, val in fields:
        body = f"{fid}{val}"
        n = len(body) + 3 + 2
        out.append(f"{n:03d}{body}\r\n")
    return "".join(out).encode("latin-1")


register(GDTAdapter())
