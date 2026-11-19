"""Paths, settings (config/settings.yaml + config/seo.yaml) and secrets (.env). Import-light on purpose."""
import os
import shutil
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BUFFER = DATA / "buffer"
CLIPS = DATA / "clips"
LOGS = ROOT / "logs"
MODELS = ROOT / "models"
PROMPTS = ROOT / "prompts"
UPLOADER = ROOT / "uploader"
DB_PATH = DATA / "state.sqlite"
PY = sys.executable

for d in (DATA, BUFFER, CLIPS, LOGS, MODELS):
    d.mkdir(parents=True, exist_ok=True)


def _load_env():
    f = ROOT / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()


def env(name, default=""):
    return os.environ.get(name, default)


def _yaml(name):
    return yaml.safe_load((ROOT / "config" / name).read_text(encoding="utf-8")) or {}


S = _yaml("settings.yaml")
SEO = _yaml("seo.yaml") if (ROOT / "config" / "seo.yaml").exists() else {}


def tool(name):
    """A CLI from the venv first (streamlink, yt-dlp), then PATH."""
    venv = Path(PY).parent
    for cand in (venv / f"{name}.exe", venv / name):
        if cand.exists():
            return str(cand)
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"{name} not found: run setup.ps1")
    return found


NO_WINDOW = getattr(__import__("subprocess"), "CREATE_NO_WINDOW", 0)
# heavy helpers (Whisper, Claude, renders) yield to the supervisor: its chat reader must never starve
LOW = NO_WINDOW | getattr(__import__("subprocess"), "BELOW_NORMAL_PRIORITY_CLASS", 0)
