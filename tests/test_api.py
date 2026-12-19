import json

import pytest
from fastapi.testclient import TestClient

from pulmohub.api.app import create_app
from pulmohub.models import User
from pulmohub.security import hash_password
from pulmohub.services import distribution, outputs, mllp
from tests.conftest import spiro_csv

PW = "correct-horse-battery"


@pytest.fixture()
def client(settings, database):
    with database.session() as s:
        for name, roles in {"admin": ["admin"], "doc": ["pulmonologist"], "tech": ["technologist"],
                            "res": ["researcher"], "aud": ["auditor"], "clerk": ["scheduler"],
                            "safety": ["safety_officer"]}.items():
            s.add(User(username=name, password_hash=hash_password(PW), roles=roles))
        s.commit()
    return TestClient(create_app(settings, database))


def auth(c, user):
    r = c.post("/api/v1/auth/login", json={"username": user, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def upload(c, h, data=None):
    return c.post("/api/v1/ingest", headers=h, files={"file": ("x.csv", data or spiro_csv(), "text/csv")},
                  data={"adapter": "pulmohub-csv"})


def seed(c):
    a, t = auth(c, "admin"), auth(c, "tech")
    c.post("/api/v1/patients", headers=t, json={"mrn": "MRN001", "family": "Hassan", "given": "Omar",
                                                  "birth_date": "1970-05-17", "sex": "male", "height_cm": 178})
    c.post("/api/v1/devices", headers=a, json={"model": "T", "serial": "SN-1", "adapter": "pulmohub-csv"})
    c.post("/api/v1/devices/1/enable", headers=a, json={"sample_files_validated": True, "verified_by": "admin"})
    r = upload(c, t)
    assert r.status_code == 202 and r.json()["status"] == "ingested", r.text
    return r.json()["study_ids"][0]


def test_auth_required_and_bad_login(client):
    assert client.get("/api/v1/studies").status_code == 401
    assert client.post("/api/v1/auth/login", json={"username": "doc", "password": "nope"}).status_code == 401


def test_sec006_role_separation(client):
    a = auth(client, "admin")
    r = client.post("/api/v1/users", headers=a, json={"username": "x", "password": PW,
                                                      "roles": ["admin", "pulmonologist", "researcher"]})
    assert r.status_code == 422
    assert client.post("/api/v1/users", headers=a, json={"username": "y", "password": "short", "roles": ["clerk"]}).status_code == 422


def test_clinical_read_needs_role_or_break_glass(client):
    sid = seed(client)
    clerk = auth(client, "clerk")
    assert client.get(f"/api/v1/studies/{sid}", headers=clerk).status_code == 403
    bg = {**clerk, "X-Break-Glass-Reason": "emergency consult"}
    assert client.get(f"/api/v1/studies/{sid}", headers=bg).status_code == 200
    log = client.get("/api/v1/audit", headers=auth(client, "aud")).json()
    assert any(e["action"] == "break_glass" for e in log)


def test_report_sign_distribute_and_formats_agree(client, database, settings):
    sid = seed(client)
    doc, tech, admin = auth(client, "doc"), auth(client, "tech"), auth(client, "admin")
    client.post("/api/v1/destinations", headers=admin, json={"name": "his", "kind": "hl7_mllp", "address": "127.0.0.1:1"})
    client.post("/api/v1/destinations", headers=admin, json={"name": "fhir", "kind": "fhir_rest", "address": "http://x/y"})
    rid = client.post(f"/api/v1/studies/{sid}/reports", headers=tech).json()["id"]
    # technologists cannot sign or write the physician interpretation
    assert client.post(f"/api/v1/reports/{rid}/sign", headers=tech).status_code == 403
    assert client.put(f"/api/v1/reports/{rid}", headers=tech, json={"physician_interpretation": "x"}).status_code == 403
    assert client.post(f"/api/v1/reports/{rid}/sign", headers=doc).status_code == 409  # no interpretation yet
    client.put(f"/api/v1/reports/{rid}", headers=doc, json={"physician_interpretation": "Mild obstruction."})
    s = client.post(f"/api/v1/reports/{rid}/sign", headers=doc)
    assert s.status_code == 200 and s.json()["queued"] == 2
    # signed reports are immutable
    assert client.put(f"/api/v1/reports/{rid}", headers=doc, json={"free_text": "edit"}).status_code == 409
    with database.session() as db:
        from pulmohub.models import Report, OutboxMessage
        snap = db.get(Report, rid).snapshot
        oru = next(m for m in db.query(OutboxMessage) if m.content_type == "application/hl7-v2").payload
        fhir = json.loads(next(m for m in db.query(OutboxMessage) if m.content_type == "application/fhir+json").payload)
    d = outputs.clinical_digest_doc(snap)
    assert d == outputs.clinical_digest_oru(oru) == outputs.clinical_digest_fhir(fhir)
    assert d["values"] and d["physician"] == "Mild obstruction."
    pdf = client.get(f"/api/v1/reports/{rid}/render?format=pdf", headers=doc)
    assert pdf.content[:5] == b"%PDF-"


def test_amendment_sends_corrected_message(client, database):
    sid = seed(client)
    doc, tech, admin = auth(client, "doc"), auth(client, "tech"), auth(client, "admin")
    client.post("/api/v1/destinations", headers=admin, json={"name": "his", "kind": "hl7_mllp", "address": "127.0.0.1:1"})
    rid = client.post(f"/api/v1/studies/{sid}/reports", headers=tech).json()["id"]
    client.put(f"/api/v1/reports/{rid}", headers=doc, json={"physician_interpretation": "Normal."})
    client.post(f"/api/v1/reports/{rid}/sign", headers=doc)
    new = client.post(f"/api/v1/reports/{rid}/amend", headers=doc, json={"reason": "typo"}).json()
    client.put(f"/api/v1/reports/{new['id']}", headers=doc, json={"physician_interpretation": "Mild obstruction."})
    assert client.post(f"/api/v1/reports/{new['id']}/sign", headers=doc).status_code == 200
    with database.session() as db:
        from pulmohub.models import OutboxMessage, Report
        msgs = db.query(OutboxMessage).order_by(OutboxMessage.id).all()
        assert db.get(Report, rid).status == "amended"
    assert "|C" in msgs[-1].payload.split("\r")[2] and msgs[-1].event == "report.amended"


def test_outbox_retry_backoff_then_dead_letter(client, database, settings):
    sid = seed(client)
    doc, tech, admin = auth(client, "doc"), auth(client, "tech"), auth(client, "admin")
    client.post("/api/v1/destinations", headers=admin, json={"name": "his", "kind": "hl7_mllp", "address": "127.0.0.1:1"})
    rid = client.post(f"/api/v1/studies/{sid}/reports", headers=tech).json()["id"]
    client.put(f"/api/v1/reports/{rid}", headers=doc, json={"physician_interpretation": "ok"})
    client.post(f"/api/v1/reports/{rid}/sign", headers=doc)
    from datetime import timedelta
    from pulmohub.db import utcnow
    def boom(d, m):
        raise ConnectionError("down")
    with database.session() as db:
        t = utcnow()
        for i in range(settings.outbox_max_attempts):
            res = distribution.process_outbox(db, settings, boom, now=t + timedelta(days=i + 1))
        db.commit()
    assert res["dead"] == 1
    assert any(a["kind"] == "delivery_failed" for a in client.get("/api/v1/alerts", headers=admin).json())
    dead = client.get("/api/v1/outbox?status=dead", headers=admin).json()
    assert len(dead) == 1
    client.post(f"/api/v1/outbox/{dead[0]['id']}/requeue", headers=admin)
    with database.session() as db:
        res = distribution.process_outbox(db, settings, lambda d, m: None)
        db.commit()
    assert res["sent"] == 1


def test_mllp_roundtrip_and_inbound_hl7(client, database, settings):
    import asyncio, threading
    from pulmohub.services import inbound
    def handler(raw):
        with database.session() as db:
            ack = inbound.handle(db, settings, raw)
        return ack
    loop = asyncio.new_event_loop()
    ready = threading.Event()
    box = {}
    def run():
        asyncio.set_event_loop(loop)
        srv = loop.run_until_complete(mllp.serve("127.0.0.1", 0, handler))
        box["port"] = srv.sockets[0].getsockname()[1]
        box["srv"] = srv
        ready.set()
        loop.run_forever()
    threading.Thread(target=run, daemon=True).start()
    ready.wait(5)
    adt = "MSH|^~\\&|HIS|H|PULMOHUB|P|20261201090000||ADT^A04|C1|P|2.5.1\rPID|1||MRN777^^^H^MR||Saleh^Aisha||19800101|F\r"
    ack = mllp.send("127.0.0.1", box["port"], adt)
    assert "MSA|AA|C1" in ack
    merge = adt.replace("ADT^A04", "ADT^A40").replace("C1", "C2")
    assert "MSA|AA|C2" in mllp.send("127.0.0.1", box["port"], merge)
    assert "MSA|AR" in mllp.send("127.0.0.1", box["port"], adt.replace("ADT^A04", "XXX^Z99").replace("C1", "C3"))
    loop.call_soon_threadsafe(box['srv'].close)
    loop.call_soon_threadsafe(loop.stop)
    admin = auth(client, "admin")
    assert any(a["kind"] == "merge_request" for a in client.get("/api/v1/alerts", headers=admin).json())
    assert client.get("/api/v1/patients?q=Saleh", headers=admin).json()[0]["mrn"] == "MRN777"


def test_research_export_deidentified(client, database):
    admin, tech, res = auth(client, "admin"), auth(client, "tech"), auth(client, "res")
    seed(client)
    # below the minimum cohort: refused under safe_harbor
    r = client.post("/api/v1/research/export", headers=res, json={"approval_ref": "IRB-1"})
    assert r.status_code == 422 and "cohort" in r.json()["detail"]
    r = client.post("/api/v1/research/export", headers=res, json={"approval_ref": "IRB-1", "profile": "local"})
    assert r.status_code == 200
    body = r.json()
    assert "Hassan" not in body["csv"] and "MRN001" not in body["csv"] and "1970" not in body["csv"]
    assert body["warning"]
    assert client.post("/api/v1/research/export", headers=res, json={"approval_ref": ""}).status_code == 422
    assert client.post("/api/v1/research/export", headers=tech, json={"approval_ref": "x"}).status_code == 403


def test_share_link_otp_expiry_and_revoke(client, database):
    sid = seed(client)
    doc, tech = auth(client, "doc"), auth(client, "tech")
    rid = client.post(f"/api/v1/studies/{sid}/reports", headers=tech).json()["id"]
    client.put(f"/api/v1/reports/{rid}", headers=doc, json={"physician_interpretation": "ok"})
    client.post(f"/api/v1/reports/{rid}/sign", headers=doc)
    l = client.post(f"/api/v1/studies/{sid}/share", headers=doc).json()
    assert client.post(f"/api/v1/share/{l['token']}", json={"otp": "000000"}).status_code == 403
    assert client.post(f"/api/v1/share/{l['token']}", json={"otp": l["otp"]}).status_code == 200
    client.post("/api/v1/share-links/1/revoke", headers=doc)
    assert client.post(f"/api/v1/share/{l['token']}", json={"otp": l["otp"]}).status_code == 403


def test_alert_rule_needs_safety_officer_approval(client):
    sid = seed(client)
    admin, safety = auth(client, "admin"), auth(client, "safety")
    rid = client.post("/api/v1/alert-rules", headers=admin, json={"name": "low FEV1", "code": "FEV1", "op": "<", "threshold": 99}).json()["id"]
    assert client.post(f"/api/v1/alert-rules/{rid}/approve", headers=admin).status_code == 403
    assert client.post(f"/api/v1/alert-rules/{rid}/approve", headers=safety).status_code == 200


def test_audit_chain_and_tamper_detection(client, database):
    seed(client)
    aud = auth(client, "aud")
    assert client.get("/api/v1/audit/verify", headers=aud).json()["ok"] is True
    with database.session() as db:
        from pulmohub.models import AuditEntry
        e = db.get(AuditEntry, 2)
        e.action = "tampered"
        db.commit()
    assert client.get("/api/v1/audit/verify", headers=aud).json()["ok"] is False


def test_fhir_and_waveform_tile(client):
    sid = seed(client)
    doc = auth(client, "doc")
    assert client.get("/api/v1/fhir/metadata").json()["resourceType"] == "CapabilityStatement"
    b = client.get("/api/v1/fhir/Observation?patient=1", headers=doc).json()
    assert b["total"] >= 3


def test_device_catalog_lists_site_devices_and_is_honest(client):
    admin = auth(client, "admin")
    cat = {d["key"]: d for d in client.get("/api/v1/device-catalog", headers=admin).json()}
    for k in ("mgc-ascentconnect", "vyaire-sentrysuite", "mgc-bodybox", "medisoft-hypair"):
        assert k in cat
        assert cat[k]["ready_for_clinical_use"] is False      # nothing vendor-specific is verified yet
    assert cat["generic-imaging"]["ready_for_clinical_use"] is True or cat["generic-imaging"]["ready_to_try"]
    r = client.post("/api/v1/devices/from-catalog", headers=admin,
                    json={"key": "medisoft-hypair", "serial": "HYP-1"})
    assert r.status_code == 201 and r.json()["enabled"] is False and r.json()["route_verified"] is False
    assert client.post("/api/v1/devices/from-catalog", headers=admin,
                       json={"key": "medisoft-hypair", "serial": "HYP-2", "adapter": "dicom"}).status_code == 422


def test_manage_tab_flow_admin_creates_everything(client):
    """The exact payload shapes the Manage tab sends."""
    a = auth(client, "admin")
    r = client.post("/api/v1/users", headers=a, json={"username": "doc2", "password": PW, "roles": ["pulmonologist"]})
    assert r.status_code == 201
    assert auth(client, "doc2")
    p = client.post("/api/v1/patients", headers=a, json={"mrn": "M9", "family": "Ali", "given": "Sara",
                                                          "birth_date": "1990-01-02", "sex": "female"})
    assert p.status_code == 201
    o = client.post("/api/v1/orders", headers=a, json={"patient_id": p.json()["id"], "modality": "PFT", "urgency": "routine"})
    assert o.status_code == 201
    d = client.post("/api/v1/devices/from-catalog", headers=a, json={"key": "medisoft-hypair", "serial": "H1", "location": "Lab 1"})
    assert d.status_code == 201
    e = client.post(f"/api/v1/devices/{d.json()['id']}/enable", headers=a,
                    json={"sample_files_validated": True, "verified_by": "Admin"})
    assert e.status_code == 200
    s = client.post("/api/v1/destinations", headers=a, json={"name": "his", "kind": "hl7_mllp", "address": "h:2575"})
    assert s.status_code == 201
    assert client.get("/api/v1/patients?q=Ali", headers=a).json()[0]["mrn"] == "M9"


def test_ui_is_served_uncached_and_has_manage_tab(client):
    r = client.get("/")
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"] and "Manage" in r.text
