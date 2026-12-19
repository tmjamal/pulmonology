"""Runtime settings, read from environment variables (PULMOHUB_*)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.environ.get(f"PULMOHUB_{name}", default)


@dataclass
class Settings:
    db_url: str = field(default_factory=lambda: _env("DB_URL", "sqlite:///./pulmohub.db"))
    evidence_dir: str = field(default_factory=lambda: _env("EVIDENCE_DIR", "./data/evidence"))
    waveform_dir: str = field(default_factory=lambda: _env("WAVEFORM_DIR", "./data/waveforms"))
    secret: str = field(default_factory=lambda: _env("SECRET", "change-me-in-production"))
    token_ttl_s: int = field(default_factory=lambda: int(_env("TOKEN_TTL_S", "900")))
    reconcile_unscheduled_after_min: int = field(
        default_factory=lambda: int(_env("RECONCILE_AFTER_MIN", "240"))
    )
    outbox_max_attempts: int = field(default_factory=lambda: int(_env("OUTBOX_MAX_ATTEMPTS", "6")))
    outbox_backoff_s: int = field(default_factory=lambda: int(_env("OUTBOX_BACKOFF_S", "30")))
    share_link_ttl_days: int = field(default_factory=lambda: int(_env("SHARE_TTL_DAYS", "7")))
    min_cohort_size: int = field(default_factory=lambda: int(_env("MIN_COHORT", "10")))
    retention_years: int = field(default_factory=lambda: int(_env("RETENTION_YEARS", "10")))
    mllp_port: int = field(default_factory=lambda: int(_env("MLLP_PORT", "2575")))
    max_failed_logins: int = field(default_factory=lambda: int(_env("MAX_FAILED_LOGINS", "5")))
    lockout_minutes: int = field(default_factory=lambda: int(_env("LOCKOUT_MIN", "15")))
    auto_link_threshold: float = 0.98
    review_threshold: float = 0.80
    # background workers are off by default so tests and CLI stay deterministic
    run_workers: bool = field(default_factory=lambda: _env("WORKERS", "0") == "1")
    env: str = field(default_factory=lambda: _env("ENV", "dev"))
    # Hospital-specific HIS destination for result messages (HL7 v2 over MLLP), optional
    reference_set_dir: str = field(default_factory=lambda: _env("REFERENCE_DIR", "./data/reference"))
