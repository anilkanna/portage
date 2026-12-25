import json, logging, sys, time
from logging.handlers import RotatingFileHandler
from .config import settings


class Json(logging.Formatter):
    def format(self, r):
        d = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(r.created)), "level": r.levelname.lower(), "logger": r.name, "message": r.getMessage()}
        if r.exc_info: d["error"] = self.formatException(r.exc_info)[-3000:]
        return json.dumps(d)


def setup():
    f = settings().log_file
    h = RotatingFileHandler(f, maxBytes=10_000_000, backupCount=3, encoding="utf-8") if f else logging.StreamHandler(sys.stdout); h.setFormatter(Json())
    root = logging.getLogger(); root.handlers, root.level = [h], logging.INFO
    for n in ("httpx", "httpx2", "httpcore", "botocore", "urllib3"): logging.getLogger(n).setLevel(logging.WARNING)      # request lines would show addresses
