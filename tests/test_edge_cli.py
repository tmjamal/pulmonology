import httpx

from edge import gateway
from pulmohub.cli import main
from tests.conftest import spiro_csv


def test_edge_buffers_when_server_down_then_forwards(tmp_path):
    folder = tmp_path / "drop"; folder.mkdir()
    (folder / "a.csv").write_bytes(spiro_csv())
    sp = gateway.Spool(str(tmp_path / "sp"))
    assert gateway.watch_once(sp, str(folder), {"adapter": "pulmohub-csv"}, set()) == 1
    down = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    r = gateway.forward(sp, "http://x", "t", down)
    assert r["retry_later"] == 1 and r["buffered"] == 1          # nothing lost while offline
    up = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(202, json={})))
    r = gateway.forward(sp, "http://x", "t", up)
    assert r["sent"] == 1 and r["buffered"] == 0


def test_edge_dedupes_same_file(tmp_path):
    f = tmp_path / "a.csv"; f.write_bytes(spiro_csv())
    sp = gateway.Spool(str(tmp_path / "sp"))
    sp.add(f, {}); sp.add(f, {})
    assert len(sp.items()) == 1


def test_cli_init_db(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PULMOHUB_DB_URL", f"sqlite:///{tmp_path}/t.db")
    assert main(["init-db"]) == 0
    assert "seeded" in capsys.readouterr().out


def test_cli_create_user_twice_is_friendly(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PULMOHUB_DB_URL", f"sqlite:///{tmp_path}/u.db")
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "a-long-enough-password")
    assert main(["create-user", "admin", "--roles", "admin"]) == 0
    assert main(["create-user", "admin", "--roles", "admin"]) == 1
    assert "already exists" in capsys.readouterr().err


def test_cli_set_password_lets_user_log_in(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from pulmohub.api.app import create_app
    from pulmohub.config import Settings
    url = f"sqlite:///{tmp_path}/p.db"
    monkeypatch.setenv("PULMOHUB_DB_URL", url)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "first-password-123")
    assert main(["create-user", "admin", "--roles", "admin"]) == 0
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "second-password-456")
    assert main(["set-password", "admin"]) == 0
    c = TestClient(create_app(Settings(db_url=url, evidence_dir=str(tmp_path / "e"), waveform_dir=str(tmp_path / "w"))))
    assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "first-password-123"}).status_code == 401
    assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "second-password-456"}).status_code == 200


def test_seed_demo_creates_viewable_study_and_is_repeatable(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PULMOHUB_DB_URL", f"sqlite:///{tmp_path}/d.db")
    monkeypatch.setenv("PULMOHUB_EVIDENCE_DIR", str(tmp_path / "e"))
    monkeypatch.setenv("PULMOHUB_WAVEFORM_DIR", str(tmp_path / "w"))
    assert main(["seed-demo"]) == 0
    assert "ingested" in capsys.readouterr().out
    assert main(["seed-demo"]) == 0
    assert "duplicate" in capsys.readouterr().out      # second run adds nothing
