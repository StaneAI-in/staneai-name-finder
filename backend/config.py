import os
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if (ROOT / ".env").exists():
    for line in (ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip().isidentifier():
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def data_dir():
    """Where the SQLite files live. Point STANEAI_DATA_DIR at a persistent disk when hosting."""
    return Path(os.getenv("STANEAI_DATA_DIR", "").strip() or ROOT / ".local")


DATA = data_dir()


def number(key, default, lower, upper):
    try:
        return max(lower, min(upper, float(os.getenv(key, default))))
    except ValueError:
        return lower


def ai_ready():
    return bool(os.getenv("OPENAI_API_KEY") and os.getenv("OPENAI_MODEL") and
                os.getenv("ENABLE_PAID_AI") == "1" and all(number(k, 0, 0, 10000) > 0
                for k in ("MAX_RUN_USD", "MODEL_INPUT_USD_PER_M", "MODEL_OUTPUT_USD_PER_M")))
