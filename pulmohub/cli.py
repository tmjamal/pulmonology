from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import select

from .config import Settings
from .db import Database


def _db(s: Settings) -> Database:
    d = Database(s.db_url)
    d.create_all()
    return d


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pulmohub")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve"); sv.add_argument("--host", default="127.0.0.1"); sv.add_argument("--port", type=int, default=8000)
    sub.add_parser("init-db")
    cu = sub.add_parser("create-user"); cu.add_argument("username"); cu.add_argument("--roles", required=True)
    sp = sub.add_parser("set-password"); sp.add_argument("username")
    sub.add_parser("seed-demo")
    bk = sub.add_parser("backup"); bk.add_argument("out")
    vb = sub.add_parser("verify-backup"); vb.add_argument("file")
    rb = sub.add_parser("restore-backup"); rb.add_argument("file"); rb.add_argument("--to", required=True)
    ml = sub.add_parser("mllp"); ml.add_argument("--host", default="0.0.0.0"); ml.add_argument("--port", type=int, default=2575)
    sub.add_parser("outbox-worker")
    ed = sub.add_parser("edge"); ed.add_argument("folder"); ed.add_argument("--spool", default="./spool")
    ed.add_argument("--url", required=True); ed.add_argument("--token", required=True)
    ed.add_argument("--adapter", default=""); ed.add_argument("--serial", default="")
    a = ap.parse_args(argv)
    s = Settings()
    if a.cmd == "serve":
        import uvicorn
        from .api.app import create_app
        if s.env != "dev" and s.secret == "change-me-in-production":
            print("refusing to start: set PULMOHUB_SECRET", file=sys.stderr)
            return 2
        uvicorn.run(create_app(s), host=a.host, port=a.port)
    elif a.cmd == "init-db":
        from . import terminology
        d = _db(s)
        with d.session() as db:
            print("terminology rows seeded:", terminology.seed_defaults(db))
            db.commit()
    elif a.cmd == "create-user":
        from .models import User
        from .security import hash_password, validate_roles
        roles = [r.strip() for r in a.roles.split(",")]
        validate_roles(roles)
        pw = getpass.getpass("password (12+ chars): ")
        if len(pw) < 12:
            print("password too short", file=sys.stderr)
            return 2
        d = _db(s)
        with d.session() as db:
            if db.execute(select(User).where(User.username == a.username)).scalar_one_or_none():
                print(f"user {a.username!r} already exists; nothing changed", file=sys.stderr)
                return 1
            db.add(User(username=a.username, password_hash=hash_password(pw), roles=roles))
            db.commit()
        print(f"created user {a.username!r} with roles {roles}")
    elif a.cmd == "set-password":
        from .models import User
        from .security import hash_password
        pw = getpass.getpass("new password (12+ chars): ")
        if len(pw) < 12 or pw != getpass.getpass("repeat: "):
            print("password too short or the two entries differ", file=sys.stderr)
            return 2
        d = _db(s)
        with d.session() as db:
            u = db.execute(select(User).where(User.username == a.username)).scalar_one_or_none()
            if not u:
                print(f"no such user {a.username!r}", file=sys.stderr)
                return 1
            u.password_hash, u.active = hash_password(pw), True
            from . import audit
            audit.log(db, "cli", "user.set_password", "user", u.id)
            db.commit()
        print(f"password updated for {a.username!r}")
    elif a.cmd == "backup":
        from . import backup
        try:
            r = backup.create(s, a.out)
        except (NotImplementedError, FileNotFoundError) as e:
            print(e, file=sys.stderr)
            return 1
        v = backup.verify(a.out)
        print(r, "verified" if v["ok"] else f"VERIFY FAILED {v}")
        return 0 if v["ok"] else 1
    elif a.cmd == "verify-backup":
        from . import backup
        v = backup.verify(a.file)
        print(v)
        return 0 if v["ok"] else 1
    elif a.cmd == "restore-backup":
        from . import backup
        try:
            print(backup.restore(a.file, a.to))
        except (ValueError, FileExistsError) as e:
            print(e, file=sys.stderr)
            return 1
        print("Files are in the folder above. Point PULMOHUB_DB_URL, PULMOHUB_EVIDENCE_DIR and PULMOHUB_WAVEFORM_DIR at the restored copies, then start the server.")
    elif a.cmd == "seed-demo":
        from . import demo
        d = _db(s)
        with d.session() as db:
            print(demo.seed(db, s))
            db.commit()
    elif a.cmd == "mllp":
        from .services import inbound, mllp
        d = _db(s)

        def handler(raw: bytes) -> str:
            with d.session() as db:
                return inbound.handle(db, s, raw)

        async def go():
            srv = await mllp.serve(a.host, a.port, handler)
            print(f"MLLP listening on {a.host}:{a.port}", flush=True)
            async with srv:
                await srv.serve_forever()
        asyncio.run(go())
    elif a.cmd == "outbox-worker":
        import time
        from .services import distribution
        d = _db(s)
        while True:
            with d.session() as db:
                r = distribution.process_outbox(db, s)
                db.commit()
            if any(r.values()):
                print(r, flush=True)
            time.sleep(5)
    elif a.cmd == "edge":
        from edge import gateway
        gateway.run(a.folder, a.spool, a.url, a.token, a.adapter, a.serial)
    return 0


if __name__ == "__main__":
    sys.exit(main())
