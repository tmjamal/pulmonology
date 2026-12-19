import socket
import threading
from datetime import timedelta

from sqlalchemy import create_engine, text

from pulmohub.db import Database, utcnow
from pulmohub.models import Device
from pulmohub.services import devices as dsvc
from tests.conftest import spiro_csv
from tests.test_api import auth, client, seed, upload  # noqa: F401


def by_serial(c, h, serial):
    return next(d for d in c.get("/api/v1/devices", headers=h).json() if d["serial"] == serial)


def test_status_never_seen_ok_silent_errors_disabled(client, database):
    a, t = auth(client, "admin"), auth(client, "tech")
    client.post("/api/v1/devices", headers=a, json={"model": "T", "serial": "SN-1", "adapter": "pulmohub-csv",
                                                   "supported_firmware": ["1.2"]})
    assert by_serial(client, a, "SN-1")["status"] == "disabled"
    client.post("/api/v1/devices/1/enable", headers=a, json={"sample_files_validated": True, "verified_by": "x"})
    assert by_serial(client, a, "SN-1")["status"] == "never_seen"
    client.post("/api/v1/patients", headers=t, json={"mrn": "MRN001", "family": "Hassan", "given": "Omar", "birth_date": "1970-05-17"})
    assert upload(client, t).json()["status"] == "ingested"
    d = by_serial(client, a, "SN-1")
    assert d["status"] == "ok" and d["studies_24h"] == 1 and d["last_seen"]
    with database.session() as db:
        dev = db.get(Device, 1)
        assert dsvc.health(db, dev, now=utcnow() + timedelta(days=3))["status"] == "silent"
    # unsupported firmware is rejected, attributed to the device and shown as an error
    r = upload(client, t, spiro_csv(firmware="9.9", acquired="2026-12-02T09:00:00")).json()
    assert r["status"] == "quarantined"
    d = by_serial(client, a, "SN-1")
    assert d["status"] == "errors" and d["open_errors"] == 1
    det = client.get("/api/v1/devices/1", headers=a).json()
    assert "firmware" in det["errors"][0]["reason"]
    q = client.get("/api/v1/quarantine", headers=a).json()
    client.post(f"/api/v1/quarantine/{q[0]['id']}/resolve", headers=a, json={"note": "firmware added to list"})
    assert by_serial(client, a, "SN-1")["status"] == "ok"


def test_config_validation_audit_and_flags(client):
    a = auth(client, "admin")
    client.post("/api/v1/devices", headers=a, json={"model": "T", "serial": "S9", "adapter": "hl7v2"})
    assert client.patch("/api/v1/devices/1/config", headers=a, json={"settings": {"port": 70000}}).status_code == 422
    assert client.patch("/api/v1/devices/1/config", headers=a, json={"settings": {"bogus": 1}}).status_code == 422
    r = client.patch("/api/v1/devices/1/config", headers=a,
                     json={"settings": {"protocol": "hl7_mllp", "host": "10.0.0.5", "port": 2576}, "location": "Lab 2"})
    assert r.status_code == 200 and r.json()["config"]["port"] == 2576 and r.json()["location"] == "Lab 2"
    assert "no_network_address" not in r.json()["flags"] and "calibration_unknown" in r.json()["flags"]
    log = client.get("/api/v1/audit", headers=a).json()
    assert any(e["action"] == "device.config" and e["detail"]["after"]["port"] == 2576 for e in log)
    assert client.patch("/api/v1/devices/1/config", headers=auth(client, "tech"), json={"settings": {}}).status_code == 403


def test_connection_test_open_and_closed_port(client):
    a = auth(client, "admin")
    client.post("/api/v1/devices", headers=a, json={"model": "T", "serial": "S9", "adapter": "hl7v2"})
    assert client.post("/api/v1/devices/1/test-connection", headers=a).status_code == 422   # nothing saved yet
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(5)
    port = srv.getsockname()[1]
    threading.Thread(target=lambda: srv.accept(), daemon=True).start()
    client.patch("/api/v1/devices/1/config", headers=a, json={"settings": {"host": "127.0.0.1", "port": port}})
    assert client.post("/api/v1/devices/1/test-connection", headers=a).json()["ok"] is True
    srv.close()
    client.patch("/api/v1/devices/1/config", headers=a, json={"settings": {"host": "127.0.0.1", "port": 1}})
    r = client.post("/api/v1/devices/1/test-connection", headers=a).json()
    assert r["ok"] is False and r["error"]


def test_system_status_reports_listener_down_and_outbox(client):
    a = auth(client, "admin")
    s = client.get("/api/v1/system/status", headers=a).json()
    mllp = next(l for l in s["listeners"] if l["name"] == "HL7 MLLP")
    assert mllp["reachable_from_server"] is False        # no listener running in the test
    assert s["audit_chain_ok"] is True and "outbox" in s
    assert client.get("/api/v1/system/status", headers=auth(client, "tech")).status_code == 403


def test_old_database_gets_new_column(tmp_path):
    url = f"sqlite:///{tmp_path}/old.db"
    e = create_engine(url)
    with e.begin() as c:
        c.execute(text("CREATE TABLE devices (id INTEGER PRIMARY KEY, model VARCHAR(120) NOT NULL, vendor VARCHAR(120) NOT NULL DEFAULT '',"
                       " serial VARCHAR(120) NOT NULL UNIQUE, device_class VARCHAR(60) NOT NULL DEFAULT 'x', location VARCHAR(120) NOT NULL DEFAULT '',"
                       " adapter VARCHAR(60) NOT NULL DEFAULT '', integration_mode VARCHAR(1) NOT NULL DEFAULT 'A', licensed_options JSON NOT NULL DEFAULT '[]',"
                       " firmware VARCHAR(60) NOT NULL DEFAULT '', supported_firmware JSON NOT NULL DEFAULT '[]', calibration_date DATE,"
                       " clock_offset_s FLOAT NOT NULL DEFAULT 0, enabled BOOLEAN NOT NULL DEFAULT 0, onboarding JSON NOT NULL DEFAULT '{}', last_message_at DATETIME)"))
        c.execute(text("INSERT INTO devices (id, model, serial) VALUES (1, 'old', 'OLD-1')"))
    Database(url).create_all()
    with Database(url).session() as db:
        assert db.get(Device, 1).config is None and db.get(Device, 1).serial == "OLD-1"
