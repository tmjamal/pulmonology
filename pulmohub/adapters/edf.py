"""EDF / EDF+ reader and writer (PSG, HSAT; DI-004, RS-003).

Reading returns physical-unit float32 samples per channel. The original file is always kept
byte-for-byte in the evidence store, so nothing is lost by this conversion.
"""
from __future__ import annotations

import struct
from array import array
from datetime import datetime

from .base import Adapter, AdapterError, ParsedStudy, ParsedWave, register


def _s(b: bytes) -> str:
    return b.decode("ascii", "replace").strip()


def read_header(data: bytes) -> dict:
    if len(data) < 256:
        raise AdapterError("EDF too short")
    ns = int(_s(data[252:256]) or 0)
    hdr = {
        "version": _s(data[0:8]), "patient": _s(data[8:88]), "recording": _s(data[88:168]),
        "startdate": _s(data[168:176]), "starttime": _s(data[176:184]),
        "header_bytes": int(_s(data[184:192])), "reserved": _s(data[192:236]),
        "n_records": int(_s(data[236:244])), "record_s": float(_s(data[244:252])), "ns": ns,
    }
    if hdr["header_bytes"] != 256 + 256 * ns:
        raise AdapterError("EDF header length mismatch")
    pos = 256
    def take(width: int) -> list[bytes]:
        nonlocal pos
        out = [data[pos + i * width: pos + (i + 1) * width] for i in range(ns)]
        pos += width * ns
        return out
    hdr["labels"] = [_s(x) for x in take(16)]
    hdr["transducer"] = [_s(x) for x in take(80)]
    hdr["unit"] = [_s(x) for x in take(8)]
    hdr["physmin"] = [float(_s(x)) for x in take(8)]
    hdr["physmax"] = [float(_s(x)) for x in take(8)]
    hdr["digmin"] = [int(_s(x)) for x in take(8)]
    hdr["digmax"] = [int(_s(x)) for x in take(8)]
    hdr["prefilter"] = [_s(x) for x in take(80)]
    hdr["spr"] = [int(_s(x)) for x in take(8)]  # samples per record
    hdr["sig_reserved"] = [_s(x) for x in take(32)]
    return hdr


class EDFAdapter(Adapter):
    name = "edf"
    modalities = ["PSG", "HSAT"]

    def sniff(self, data: bytes) -> bool:
        return len(data) > 256 and data[:8] == b"0       "

    def parse(self, data: bytes, **ctx) -> list[ParsedStudy]:
        h = read_header(data)
        ns, nrec = h["ns"], h["n_records"]
        rec_len = sum(h["spr"]) * 2
        body = data[h["header_bytes"]:]
        if nrec < 0:
            nrec = len(body) // rec_len if rec_len else 0
        if len(body) < nrec * rec_len:
            raise AdapterError(f"EDF truncated: expected {nrec * rec_len} data bytes, found {len(body)}")
        chans = [array("f") for _ in range(ns)]
        ints = array("h")
        ints.frombytes(body[: nrec * rec_len])
        if struct.pack("=h", 1) != struct.pack("<h", 1):  # big-endian host
            ints.byteswap()
        pos = 0
        for _ in range(nrec):
            for i in range(ns):
                n = h["spr"][i]
                gain = (h["physmax"][i] - h["physmin"][i]) / (h["digmax"][i] - h["digmin"][i])
                off = h["physmin"][i] - gain * h["digmin"][i]
                seg = ints[pos:pos + n]
                chans[i].extend(gain * v + off for v in seg)
                pos += n
        waves = []
        for i in range(ns):
            if h["labels"][i] == "EDF Annotations":
                continue
            waves.append(ParsedWave(
                label=h["labels"][i], sampling_hz=h["spr"][i] / h["record_s"], samples=chans[i],
                unit=h["unit"][i], declared_samples=h["spr"][i] * nrec))
        try:
            dd, mm, yy = h["startdate"].split(".")
            hh, mi, ss = h["starttime"].split(".")
            yy_i = int(yy)
            year = 1900 + yy_i if yy_i >= 85 else 2000 + yy_i
            start = datetime(year, int(mm), int(dd), int(hh), int(mi), int(ss))
        except ValueError:
            start = None
        study = ParsedStudy(
            adapter=self.name, modality=ctx.get("modality", "PSG"), acquired_local=start,
            device_serial=ctx.get("device_serial"), waveforms=waves,
            tz_offset_min=int(ctx.get("tz_offset_min", 0)),
            patient=ctx.get("patient", {}), accession=ctx.get("accession"),
            meta={"edf_patient_field": h["patient"], "edf_recording_field": h["recording"]},
        )
        return [study]


def write_edf(channels: list[tuple[str, float, str, list[float]]], *, start: datetime,
              patient: str = "X X X X", recording: str = "Startdate X X X X",
              record_s: float = 1.0) -> bytes:
    """Write (label, sampling_hz, unit, physical samples) channels as EDF. Used for research export."""
    ns = len(channels)
    spr = [int(round(hz * record_s)) for _, hz, _, _ in channels]
    nrec = max(len(s) // n for (_, _, _, s), n in zip(channels, spr)) if ns else 0
    pm = [min(s) if s else 0.0 for *_, s in channels]
    px = [max(s) if s else 1.0 for *_, s in channels]
    px = [b if b > a else a + 1.0 for a, b in zip(pm, px)]
    dmin, dmax = -32768, 32767

    def pad(x: str, n: int) -> bytes:
        return x.encode("ascii", "replace")[:n].ljust(n)

    head = bytearray()
    head += pad("0", 8) + pad(patient, 80) + pad(recording, 80)
    head += pad(start.strftime("%d.%m.%y"), 8) + pad(start.strftime("%H.%M.%S"), 8)
    head += pad(str(256 + 256 * ns), 8) + pad("", 44) + pad(str(nrec), 8) + pad(f"{record_s:g}", 8) + pad(str(ns), 4)
    for field_w, vals in [
        (16, [c[0] for c in channels]), (80, [""] * ns), (8, [c[2] for c in channels]),
        (8, [f"{v:.6g}" for v in pm]), (8, [f"{v:.6g}" for v in px]),
        (8, [str(dmin)] * ns), (8, [str(dmax)] * ns), (80, [""] * ns),
        (8, [str(n) for n in spr]), (32, [""] * ns),
    ]:
        for v in vals:
            head += pad(v, field_w)
    body = array("h")
    for r in range(nrec):
        for i, (_, _, _, s) in enumerate(channels):
            gain = (px[i] - pm[i]) / (dmax - dmin)
            for v in s[r * spr[i]:(r + 1) * spr[i]]:
                body.append(max(dmin, min(dmax, int(round((v - pm[i]) / gain + dmin)))))
    if struct.pack("=h", 1) != struct.pack("<h", 1):
        body.byteswap()
    return bytes(head) + body.tobytes()


def blank_header_identifiers(data: bytes) -> bytes:
    """De-identify an EDF header: patient and recording fields, start date (RS-009)."""
    out = bytearray(data)
    out[8:88] = b"X X X X".ljust(80)
    out[88:168] = b"Startdate X X X X".ljust(80)
    out[168:176] = b"01.01.85"
    return bytes(out)


register(EDFAdapter())
