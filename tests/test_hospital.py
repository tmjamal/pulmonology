import sqlite3
import zipfile

from pulmohub.backup import create, restore, verify
from pulmohub.cli import main
from tests.conftest import spiro_csv
from tests.test_api import PW, auth, client, seed, upload  # noqa: F401


def test_patient_list_without_query_and_chart(client):
    t = auth(client, "tech")
    assert client.get("/api/v1/patients", headers=t).json() == []
    sid = seed(client)
    lst = client.get("/api/v1/patients", headers=t).json()
    assert lst and lst[0]["mrn"] == "MRN001"
    assert client.get("/api/v1/patients?q=x", headers=t).status_code == 422
    chart = client.get(f"/api/v1/patients/{lst[0]['id']}", headers=t).json()
    assert chart["studies"][0]["id"] == sid and chart["studies"][0]["patient"].startswith("Hassan")
    assert client.get(f"/api/v1/patients/{lst[0]['id']}", headers=auth(client, "clerk")).status_code == 403   # no clinical role


def test_orders_list_schedule_status(client):
    a, clerk = auth(client, "admin"), auth(client, "clerk")
    pid = client.post("/api/v1/patients", headers=a, json={"mrn": "M5", "family": "Noor", "given": "Lina"}).json()["id"]
    oid = client.post("/api/v1/orders", headers=clerk, json={"patient_id": pid, "modality": "PFT"}).json()["id"]
    r = client.post(f"/api/v1/orders/{oid}/schedule", headers=clerk, json={"at": "2026-12-20T09:00:00", "room": "R1", "duration_min": 30})
    assert r.json()["warnings"] == []
    oid2 = client.post("/api/v1/orders", headers=clerk, json={"patient_id": pid, "modality": "PFT"}).json()["id"]
    r = client.post(f"/api/v1/orders/{oid2}/schedule", headers=clerk, json={"at": "2026-12-20T09:15:00", "room": "R1"})
    assert any("double-booked" in w for w in r.json()["warnings"])       # warns, does not block
    rows = client.get("/api/v1/orders?day=2026-12-20", headers=clerk).json()
    assert len(rows) == 2 and rows[0]["patient"].startswith("Noor")
    assert client.post(f"/api/v1/orders/{oid}/status", headers=auth(client, "tech"), json={"status": "arrived"}).json()["status"] == "arrived"
    assert client.post(f"/api/v1/orders/{oid}/status", headers=auth(client, "tech"), json={"status": "nonsense"}).status_code == 422


def test_lockout_unlock_disable_and_roles(client):
    a = auth(client, "admin")
    for _ in range(5):
        assert client.post("/api/v1/auth/login", json={"username": "tech", "password": "wrong"}).status_code == 401
    r = client.post("/api/v1/auth/login", json={"username": "tech", "password": PW})
    assert r.status_code == 423                                         # locked even with the right password
    uid = next(u["id"] for u in client.get("/api/v1/users", headers=a).json() if u["username"] == "tech")
    assert next(u for u in client.get("/api/v1/users", headers=a).json() if u["id"] == uid)["locked"] is True
    client.patch(f"/api/v1/users/{uid}", headers=a, json={"unlock": True})
    assert client.post("/api/v1/auth/login", json={"username": "tech", "password": PW}).status_code == 200
    client.patch(f"/api/v1/users/{uid}", headers=a, json={"active": False})
    assert client.post("/api/v1/auth/login", json={"username": "tech", "password": PW}).status_code == 401
    me = next(u["id"] for u in client.get("/api/v1/users", headers=a).json() if u["username"] == "admin")
    assert client.patch(f"/api/v1/users/{me}", headers=a, json={"active": False}).status_code == 422
    assert client.patch(f"/api/v1/users/{me}", headers=a, json={"roles": ["pulmonologist"]}).status_code == 422
    assert client.patch(f"/api/v1/users/{uid}", headers=a, json={"roles": ["admin", "pulmonologist", "researcher"]}).status_code == 422
    assert client.get("/api/v1/users", headers=auth(client, "doc")).status_code == 403


def test_temp_password_forces_change_flag_and_change_works(client):
    a = auth(client, "admin")
    uid = next(u["id"] for u in client.get("/api/v1/users", headers=a).json() if u["username"] == "doc")
    client.patch(f"/api/v1/users/{uid}", headers=a, json={"temp_password": "Temporary-Pass-1"})
    r = client.post("/api/v1/auth/login", json={"username": "doc", "password": "Temporary-Pass-1"}).json()
    assert r["must_change_password"] is True
    h = {"Authorization": "Bearer " + r["token"]}
    assert client.post("/api/v1/auth/change-password", headers=h, json={"old_password": "Temporary-Pass-1", "new_password": "short"}).status_code == 422
    assert client.post("/api/v1/auth/change-password", headers=h, json={"old_password": "wrong", "new_password": "Brand-New-Pass-22"}).status_code == 403
    assert client.post("/api/v1/auth/change-password", headers=h, json={"old_password": "Temporary-Pass-1", "new_password": "Brand-New-Pass-22"}).status_code == 200
    assert client.post("/api/v1/auth/login", json={"username": "doc", "password": "Brand-New-Pass-22"}).json()["must_change_password"] is False


def test_backup_verify_detect_corruption_and_restore(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PULMOHUB_DB_URL", f"sqlite:///{tmp_path}/live.db")
    monkeypatch.setenv("PULMOHUB_EVIDENCE_DIR", str(tmp_path / "e"))
    monkeypatch.setenv("PULMOHUB_WAVEFORM_DIR", str(tmp_path / "w"))
    assert main(["seed-demo"]) == 0
    out = str(tmp_path / "b.zip")
    assert main(["backup", out]) == 0 and "verified" in capsys.readouterr().out
    assert verify(out)["ok"]
    target = tmp_path / "restored"
    from pulmohub.config import Settings
    assert restore(out, str(target))["files"] >= 3
    con = sqlite3.connect(str(target / "db" / "pulmohub.db"))
    assert con.execute("select count(*) from patients").fetchone()[0] == 1
    assert main(["restore-backup", out, "--to", str(target)]) == 1          # refuses a non-empty target
    # flip one byte inside the zip's evidence file -> verify must fail
    bad = str(tmp_path / "bad.zip")
    with zipfile.ZipFile(out) as zin, zipfile.ZipFile(bad, "w") as zout:
        for n in zin.namelist():
            data = zin.read(n)
            if n.startswith("evidence/") and not data.startswith(b"x"):
                data = b"x" + data[1:]
            zout.writestr(n, data)
    assert verify(bad)["ok"] is False and main(["verify-backup", bad]) == 1


def test_sliding_session_refreshes_only_when_half_spent_and_idle_expires(client):
    import time
    from pulmohub.security import make_token
    ttl = 900
    fresh = {"Authorization": "Bearer " + make_token("test-secret", "doc", ttl)}
    assert "x-refresh-token" not in client.get("/api/v1/device-catalog", headers=fresh).headers
    old = {"Authorization": "Bearer " + make_token("test-secret", "doc", 200)}          # under half left
    r = client.get("/api/v1/device-catalog", headers=old)
    assert r.status_code == 200 and "x-refresh-token" in r.headers
    new = {"Authorization": "Bearer " + r.headers["x-refresh-token"]}
    assert client.get("/api/v1/device-catalog", headers=new).status_code == 200
    expired = {"Authorization": "Bearer " + make_token("test-secret", "doc", -5)}
    assert client.get("/api/v1/device-catalog", headers=expired).status_code == 401
