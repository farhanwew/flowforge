"""Dumps the FastAPI app's OpenAPI schema to a static JSON file, consumed by
web/'s TS typegen step (`npm run typegen` -> openapi-typescript).

Deliberately NOT a live-server-dependent generator (e.g. hitting a running
`uvicorn` instance's /openapi.json): this just introspects `app.openapi()`
directly, so it's deterministic and CI-friendly -- no "is the backend up
and reachable" dependency, no port to manage, no race with the dev server
starting. See Prompts/06-realtime-dashboard.md.

Usage (from backend/, so `app` resolves on the path):
    PYTHONPATH=. uv run python scripts/export_openapi.py [output_path]
"""

import json
import sys
from pathlib import Path

from app.main import app

DEFAULT_OUTPUT = Path(__file__).parent.parent.parent / "web" / "openapi.json"


def main() -> None:
    output_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(app.openapi(), indent=2) + "\n")
    print(f"wrote {output_path}")


if __name__ == "__main__":
    main()
