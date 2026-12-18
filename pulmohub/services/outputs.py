"""One report document -> HL7 v2 ORU, FHIR R4 Bundle, HTML and PDF (FR-032).

All formats are generated from the same ReportDocument dict, so clinical content cannot diverge.
`clinical_digest_*` functions extract (code, value, unit) + interpretation back out of each format
so tests can prove the contents are identical.
"""
from __future__ import annotations

import io
import json
from datetime import datetime
from html import escape as html_escape
from typing import Any

from ..adapters.hl7v2 import escape, parse_message, unescape


def _ts(v: str | None) -> str:
    if not v:
        return ""
    return datetime.fromisoformat(v).strftime("%Y%m%d%H%M%S")


def build_oru(doc: dict, message_id: str, corrected: bool = False) -> str:
    p, st = doc["patient"], doc["study"]
    now = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    sex = {"male": "M", "female": "F", "other": "O"}.get(p.get("sex") or "", "U")
    segs = [
        f"MSH|^~\\&|PULMOHUB|PULMONOLOGY|HIS|HOSPITAL|{now}||ORU^R01^ORU_R01|{message_id}|P|2.5.1",
        f"PID|1||{escape(p.get('mrn') or '')}^^^HOSPITAL^MR||{escape(p.get('family') or '')}^{escape(p.get('given') or '')}"
        f"||{(p.get('birth_date') or '').replace('-', '')}|{sex}",
    ]
    placer = st.get("accession") or str(st["id"])
    obr = [""] * 26
    obr[0], obr[1], obr[2], obr[3] = "OBR", "1", placer, placer
    obr[4] = f"{st['modality']}^{escape(doc['report']['template'])} report^L"
    obr[7] = _ts(st.get("acquired_at"))
    obr[25] = "C" if corrected else "F"
    segs.append("|".join(obr))
    n = 0
    for o in doc["observations"]:
        n += 1
        if o["value_num"] is not None:
            sys_ = "LN" if o["code_system"] == "http://loinc.org" else ("L" if "local" in o["code_system"] else "PHD")
            unit = f"{escape(o['unit'])}^^UCUM" if o["unit"] else ""
            segs.append("|".join(["OBX", str(n), "NM", f"{escape(o['code'])}^{escape(o['display'])}^{sys_}", "",
                                  repr(float(o["value_num"])), unit, "", "", "", "", "C" if corrected else "F",
                                  "", "", _ts(o.get("effective_at"))]))
        else:
            segs.append("|".join(["OBX", str(n), "TX", f"{escape(o['code'])}^{escape(o['display'])}^L", "",
                                  escape(o.get("value_str") or ""), "", "", "", "", "", "F", "", "", ""]))
    for label, key in (("Device interpretation", "device_interpretation"),
                       ("Physician interpretation", "physician_interpretation")):
        text = doc["report"].get(key)
        if text:
            n += 1
            segs.append("|".join(["OBX", str(n), "TX", f"{key.upper()}^{label}^L", "", escape(text), "", "", "", "",
                                  "", "C" if corrected else "F", "", "", ""]))
    if corrected and doc["report"].get("amendment_reason"):
        n += 1
        segs.append("|".join(["OBX", str(n), "TX", "AMENDMENT^Amendment reason^L", "",
                              escape(doc["report"]["amendment_reason"]), "", "", "", "", "", "C", "", "", ""]))
    return "\r".join(segs) + "\r"


def build_fhir_bundle(doc: dict, corrected: bool = False) -> dict:
    p, st, rep = doc["patient"], doc["study"], doc["report"]
    pid = f"patient-{p['id']}"
    entries: list[dict] = [{
        "fullUrl": f"urn:uuid:{pid}",
        "resource": {"resourceType": "Patient", "id": pid,
                     "identifier": [{"system": "urn:hospital:mrn", "value": p.get("mrn")}],
                     "name": [{"family": p.get("family"), "given": [p.get("given")]}],
                     "gender": p.get("sex") or "unknown", "birthDate": p.get("birth_date")},
        "request": {"method": "PUT", "url": f"Patient/{pid}"},
    }]
    refs = []
    for o in doc["observations"]:
        rid = f"obs-{o['id']}"
        res: dict[str, Any] = {
            "resourceType": "Observation", "id": rid, "status": "corrected" if corrected else "final",
            "code": {"coding": [{"system": o["code_system"], "code": o["code"], "display": o["display"]}]},
            "subject": {"reference": f"Patient/{pid}"},
            "effectiveDateTime": o.get("effective_at"),
        }
        if o["value_num"] is not None:
            res["valueQuantity"] = {"value": o["value_num"], "unit": o["unit"],
                                    "system": "http://unitsofmeasure.org", "code": o["unit"]}
        else:
            res["valueString"] = o.get("value_str")
        entries.append({"fullUrl": f"urn:uuid:{rid}", "resource": res,
                        "request": {"method": "PUT", "url": f"Observation/{rid}"}})
        refs.append({"reference": f"Observation/{rid}"})
    conclusion = rep.get("physician_interpretation") or ""
    dr = {
        "resourceType": "DiagnosticReport", "id": f"report-{rep['id']}",
        "status": "corrected" if corrected else "final",
        "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0074", "code": "RESP"}]}],
        "code": {"text": f"{st['modality']} {rep['template']} report"},
        "subject": {"reference": f"Patient/{pid}"}, "effectiveDateTime": st.get("acquired_at"),
        "issued": rep.get("signed_at"), "performer": [{"display": rep.get("signed_by")}],
        "result": refs, "conclusion": conclusion,
        "extension": [{"url": "urn:pulmohub:device-interpretation", "valueString": rep.get("device_interpretation") or ""}],
    }
    if rep.get("amendment_reason"):
        dr["extension"].append({"url": "urn:pulmohub:amendment-reason", "valueString": rep["amendment_reason"]})
    entries.append({"fullUrl": f"urn:uuid:{dr['id']}", "resource": dr,
                    "request": {"method": "PUT", "url": f"DiagnosticReport/{dr['id']}"}})
    return {"resourceType": "Bundle", "type": "transaction", "entry": entries}


def clinical_digest_doc(doc: dict) -> dict:
    return {
        "values": sorted((o["code"], round(float(o["value_num"]), 6), o["unit"])
                         for o in doc["observations"] if o["value_num"] is not None),
        "physician": doc["report"].get("physician_interpretation") or "",
        "device": doc["report"].get("device_interpretation") or "",
    }


def clinical_digest_oru(text: str) -> dict:
    msg = parse_message(text)
    values, phys, dev = [], "", ""
    for s in msg.all("OBX"):
        if s.f(2) == "NM":
            values.append((s.f(3, 1), round(float(s.f(5)), 6), s.f(6, 1)))
        elif s.f(3, 1) == "PHYSICIAN_INTERPRETATION":
            phys = s.f(5)
        elif s.f(3, 1) == "DEVICE_INTERPRETATION":
            dev = s.f(5)
    return {"values": sorted(values), "physician": phys, "device": dev}


def clinical_digest_fhir(bundle: dict) -> dict:
    values, phys, dev = [], "", ""
    for e in bundle["entry"]:
        r = e["resource"]
        if r["resourceType"] == "Observation" and "valueQuantity" in r:
            q = r["valueQuantity"]
            values.append((r["code"]["coding"][0]["code"], round(float(q["value"]), 6), q["unit"]))
        elif r["resourceType"] == "DiagnosticReport":
            phys = r.get("conclusion", "")
            dev = next((x["valueString"] for x in r.get("extension", [])
                        if x["url"] == "urn:pulmohub:device-interpretation"), "")
    return {"values": sorted(values), "physician": phys, "device": dev}


def render_html(doc: dict) -> str:
    rep, p, st = doc["report"], doc["patient"], doc["study"]
    rtl = rep.get("language", "en") in ("ar", "he", "fa", "ur")
    rows = "".join(
        f"<tr><td>{html_escape(o['display'])}</td><td dir='ltr'>{'' if o['value_num'] is None else f'{o['value_num']:g}'}"
        f"{html_escape(' ' + o['unit']) if o['unit'] else ''}</td><td>{html_escape(o['source'])}</td></tr>"
        for o in doc["observations"])
    ref = rep.get("reference_set") or {}
    amend = (f"<p><b>AMENDED (version {rep['version']}):</b> {html_escape(rep['amendment_reason'])}</p>"
             if rep.get("amendment_reason") else "")
    return (
        f"<!doctype html><html lang='{rep.get('language', 'en')}' dir='{'rtl' if rtl else 'ltr'}'><meta charset='utf-8'>"
        f"<title>Report {rep['id']}</title><body style='font-family:sans-serif;max-width:800px;margin:2em auto'>"
        f"<h1>{html_escape(st['modality'])} report</h1>{amend}"
        f"<p><b>{html_escape(p.get('family') or '')}, {html_escape(p.get('given') or '')}</b> "
        f"MRN {html_escape(p.get('mrn') or '')} &middot; DOB {p.get('birth_date') or ''}</p>"
        f"<p>Acquired (UTC): {st.get('acquired_at') or ''}</p>"
        f"<table border='1' cellpadding='4' style='border-collapse:collapse'><tr><th>Measurement</th><th>Value</th><th>Source</th></tr>{rows}</table>"
        f"<h2>Device interpretation</h2><p>{html_escape(rep.get('device_interpretation') or '(none)')}</p>"
        f"<h2>Physician interpretation</h2><p>{html_escape(rep.get('physician_interpretation') or '')}</p>"
        f"<p>Reference equations: {html_escape(ref.get('name', 'n/a'))} {html_escape(str(ref.get('version', '')))}</p>"
        f"<p>Signed by {html_escape(rep.get('signed_by') or '')} at {rep.get('signed_at') or ''} UTC</p></body></html>")


def render_pdf(doc: dict) -> bytes:
    """Plain PDF via reportlab. NOT PDF/A and Latin text only: see docs/GAPS.md."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = 800
    def line(t: str, size: int = 10):
        nonlocal y
        c.setFont("Helvetica", size)
        c.drawString(40, y, t[:110])
        y -= size + 4
    p, rep, st = doc["patient"], doc["report"], doc["study"]
    line(f"{st['modality']} report", 16)
    if rep.get("amendment_reason"):
        line(f"AMENDED v{rep['version']}: {rep['amendment_reason']}", 10)
    line(f"{p.get('family')}, {p.get('given')}   MRN {p.get('mrn')}   DOB {p.get('birth_date')}")
    line(f"Acquired (UTC): {st.get('acquired_at')}")
    y -= 6
    for o in doc["observations"]:
        if o["value_num"] is not None:
            line(f"{o['display']}: {o['value_num']:g} {o['unit']}  [{o['source']}]")
    y -= 6
    line("Device interpretation: " + (rep.get("device_interpretation") or "(none)"))
    line("Physician interpretation: " + (rep.get("physician_interpretation") or ""))
    line(f"Signed by {rep.get('signed_by')} at {rep.get('signed_at')} UTC")
    c.save()
    return buf.getvalue()
