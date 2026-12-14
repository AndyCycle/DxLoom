from pathlib import Path
import json, unicodedata

P = Path(__file__).resolve().parent


def normalize(t):
    return unicodedata.normalize("NFKC", t).strip().strip(".。").strip()


def load(path):
    return json.loads(path.read_text(encoding="utf8"))
