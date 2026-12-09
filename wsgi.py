"""Production WSGI entrypoint for LibraCore 3.0 (Waitress / Gunicorn compatible)."""

from __future__ import annotations

import os
from pathlib import Path

from backend.app import create_app
from backend.cli import load_env_file

PROJECT_ROOT = Path(__file__).resolve().parent
load_env_file(PROJECT_ROOT / ".env")

app = create_app()


def main() -> None:
    host = os.environ.get("LIBRACORE_HOST", "0.0.0.0")
    port = int(os.environ.get("LIBRACORE_PORT", os.environ.get("PORT", "5000")))
    threads = int(os.environ.get("LIBRACORE_THREADS", "8"))
    try:
        from waitress import serve
    except ImportError as exc:
        raise SystemExit(
            "Waitress is not installed. Run: python -m pip install -r requirements.txt"
        ) from exc
    print(f"Serving LibraCore 3.0 via Waitress on http://{host}:{port} (threads={threads})")
    serve(app, host=host, port=port, threads=threads)


if __name__ == "__main__":
    main()
