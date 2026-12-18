"""Generic documented CSV adapter ("pulmohub-csv-1").

Vendors differ, so real vendor adapters are added per device model once sample files and a
conformance statement exist (DI-001). This adapter defines the simplest file a vendor
export script or middleware can produce, and is the template for new adapters.

    #format=pulmohub-csv-1
    #modality=PFT
    #mrn=12345            (also family, given, dob, sex, height_cm, weight_kg)
    #accession=ACC1
    #device_serial=SN1
    #firmware=1.2
    #acquired=2026-12-01T09:30:00
    #tz_offset_min=180
    code,name,value,unit
    FEV1,FEV1,3.1,L
    #waveform label=flow hz=100 unit=L/s
    0.0
    0.5
"""
from __future__ import annotations

import csv
import io
import re
from array import array
from datetime import datetime

from .base import Adapter, AdapterError, ParsedObs, ParsedStudy, ParsedWave, parse_date, register


class PulmoCSVAdapter(Adapter):
    name = "pulmohub-csv"
    modalities = ["PFT", "ABG", "FENO", "VENT", "OTHER"]

    def sniff(self, data: bytes) -> bool:
        return data[:64].decode("utf-8", "ignore").lstrip().startswith("#format=pulmohub-csv-1")

    def parse(self, data: bytes, **ctx) -> list[ParsedStudy]:
        text = data.decode("utf-8-sig")
        header: dict[str, str] = {}
        table_lines: list[str] = []
        waves: list[tuple[dict, list[float]]] = []
        cur_wave: tuple[dict, list[float]] | None = None
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.startswith("#waveform"):
                attrs = dict(re.findall(r"(\w+)=(\S+)", line))
                if "hz" not in attrs:
                    raise AdapterError("waveform section without hz")
                cur_wave = (attrs, [])
                waves.append(cur_wave)
            elif line.startswith("#"):
                k, _, v = line[1:].partition("=")
                header[k.strip()] = v.strip()
                cur_wave = None
            elif cur_wave is not None:
                try:
                    cur_wave[1].append(float(line))
                except ValueError as e:
                    raise AdapterError(f"bad waveform sample {line!r}") from e
            else:
                table_lines.append(line)
        if header.get("format") != "pulmohub-csv-1":
            raise AdapterError("missing #format=pulmohub-csv-1")
        s = ParsedStudy(
            adapter=self.name, modality=header.get("modality", "OTHER"),
            accession=header.get("accession") or None,
            device_serial=header.get("device_serial") or ctx.get("device_serial"),
            device_model=header.get("device_model"), firmware=header.get("firmware"),
            tz_offset_min=int(header.get("tz_offset_min", ctx.get("tz_offset_min", 0))),
            patient={
                "mrn": header.get("mrn") or None, "family": header.get("family", ""),
                "given": header.get("given", ""), "birth_date": parse_date(header.get("dob", "")),
                "sex": header.get("sex", "unknown"),
                "height_cm": _f(header.get("height_cm")), "weight_kg": _f(header.get("weight_kg")),
            },
        )
        if header.get("acquired"):
            try:
                s.acquired_local = datetime.fromisoformat(header["acquired"])
            except ValueError as e:
                raise AdapterError(f"bad #acquired {header['acquired']!r}") from e
        if table_lines:
            for row in csv.DictReader(io.StringIO("\n".join(table_lines))):
                if not row.get("code"):
                    continue
                num = _f(row.get("value"))
                s.observations.append(ParsedObs(
                    local_code=row["code"], name=row.get("name", ""), value=num,
                    text=None if num is not None else row.get("value"), unit=row.get("unit", "")))
        for attrs, vals in waves:
            s.waveforms.append(ParsedWave(
                label=attrs.get("label", "ch"), sampling_hz=float(attrs["hz"]),
                samples=array("f", vals), unit=attrs.get("unit", ""),
                declared_samples=int(attrs["n"]) if "n" in attrs else None))
        if not s.observations and not s.waveforms:
            raise AdapterError("file has no observations and no waveforms")
        return [s]


def _f(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


register(PulmoCSVAdapter())
