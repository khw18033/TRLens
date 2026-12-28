"""Settings of the TRLens web server.

Read from the JSON file named by the TRLENS_SETTINGS environment variable, else web/config.json when it
exists, else defaults. Relative paths in the file are resolved against the folder of the file. No
credentials are ever stored here: the team ID and access code are typed into the screen and the
gateway's access token lives only in the browser's memory.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

log = logging.getLogger("trlens")

APP_DIR = Path(__file__).resolve().parent      # web/app
WEB_DIR = APP_DIR.parent                       # web/
ROOT_DIR = WEB_DIR.parent                      # repository root


class SettingsFile(BaseModel):
    """The settings file as written. An unknown key is refused (a misspelt key is not silently ignored)."""
    model_config = ConfigDict(extra="forbid")

    # The assessment gateway, the only remote service. No default: it is set in web/config.json
    # (or TRLENS_GATEWAY_URL) on each computer and never committed.
    gateway_url: str = ""
    port: int = 8090                       # used by scripts/start; the server binds 127.0.0.1 only
    data_dir: str | None = None            # default: web/data
    reports_dir: str | None = None         # default: <repository>/local-reports
    fixtures_dir: str | None = None        # default: <repository>/samples
    # Sample mode: the screen opens the sample jobs (labelled Sample data) instead of sending PDFs.
    # Off unless asked for (scripts/start_sample.sh, or TRLENS_SAMPLES=1): never switched on by itself.
    samples: bool = False
    # Accounts (docs/DESIGN_F2_F3_ko.md, section 2). off: as before, no sign-in, the demo PIN switches to
    # the TTO screen. server: sign-in required, no PIN, the server checks every request.
    accounts: Literal["off", "server"] = "off"
    session_hours: int = Field(12, ge=1, le=168)   # server: a session ends this long after its last use
    allow_signup: bool = True                      # server: anyone may create an account


@dataclass(frozen=True)
class Config:
    settings_file: Path | None
    gateway_url: str
    port: int
    data_dir: Path
    reports_dir: Path
    fixtures_dir: Path
    samples: bool
    accounts: str                  # off | server
    session_hours: int
    allow_signup: bool


def load_config() -> Config:
    name = os.environ.get("TRLENS_SETTINGS", "").strip()
    path = Path(name).expanduser().resolve() if name else (WEB_DIR / "config.json")
    raw: dict = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"settings {path}: not a readable JSON file ({exc})") from exc
        if not isinstance(raw, dict):
            raise RuntimeError(f"settings {path}: the file must hold a JSON object")
    elif name:
        log.warning("TRLENS_SETTINGS %s does not exist: default settings are used", path)
    try:
        s = SettingsFile.model_validate(raw)
    except ValidationError as exc:
        raise RuntimeError(f"settings {path}: {exc}") from exc
    base = path.parent if path.is_file() else Path.cwd()

    def resolve(p: str | None) -> Path | None:
        return None if p is None else (base / Path(p).expanduser()).resolve()

    samples = _flag(os.environ.get("TRLENS_SAMPLES"), s.samples)
    if s.accounts == "server" and samples:
        # sample mode relies on the demo PIN; together they would leave the TTO screen open to anyone
        raise RuntimeError(f"settings {path}: accounts \"server\" cannot run in sample mode "
                           "(samples, TRLENS_SAMPLES); use accounts \"off\" for samples")
    return Config(
        settings_file=path if path.is_file() else None,
        # TRLENS_GATEWAY_URL overrides the file (development against web/tests/fake_gateway.py).
        gateway_url=(os.environ.get("TRLENS_GATEWAY_URL", "").strip() or s.gateway_url).rstrip("/"),
        port=s.port,
        data_dir=resolve(s.data_dir) or WEB_DIR / "data",
        reports_dir=resolve(s.reports_dir) or ROOT_DIR / "local-reports",
        fixtures_dir=resolve(s.fixtures_dir) or ROOT_DIR / "samples",
        samples=samples,
        accounts=s.accounts,
        session_hours=s.session_hours,
        allow_signup=s.allow_signup,
    )


def _flag(env: str | None, default: bool) -> bool:
    """TRLENS_SAMPLES=1/true/yes/on turns sample mode on for one run, 0/false/no/off turns it off."""
    v = (env or "").strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    return default
