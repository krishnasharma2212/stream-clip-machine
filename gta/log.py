"""One log for everything: logs/gta.log (rotated) + stdout. `log("discover", "msg")`."""
import logging
import logging.handlers
import sys

from .config import LOGS

_logger = logging.getLogger("gta")
if not _logger.handlers:
    _logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(message)s", "%m-%d %H:%M:%S")
    fh = logging.handlers.RotatingFileHandler(LOGS / "gta.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt)
    _logger.addHandler(fh)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    _logger.addHandler(sh)


def log(area, msg):
    _logger.info(f"[{area}] {msg}")


def err(area, msg):
    _logger.error(f"[{area}] ERROR {msg}")
