#!/usr/bin/env python3
"""One command start: python3 run.py

Optional: python3 run.py acceptance   runs the acceptance scenario and exits.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from team.server import serve
from team.store import Store
from team.workflows import run_acceptance


def main():
    data_dir = os.environ.get("TEAM_DATA_DIR", "data")
    if len(sys.argv) > 1 and sys.argv[1] == "acceptance":
        store = Store(data_dir)
        result = run_acceptance(store)
        print(json.dumps(
            {"run_id": result["run_id"], "passed": result["passed"],
             "checks": result["checks"], "ledger": result["ledger"],
             "video_status": result["video"].get("status"),
             "render_status": result["render"].get("status")},
            ensure_ascii=False, indent=2))
        return 0 if result["passed"] else 1
    host = os.environ.get("TEAM_HOST", "127.0.0.1")
    port = int(os.environ.get("TEAM_PORT", "8765"))
    server = serve(host, port, data_dir)
    print(f"Ten Agent Team control room: http://{host}:{port}")
    print("For remote access, terminate TLS at a trusted reverse proxy "
          "and set TEAM_COOKIE_SECURE=1.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
