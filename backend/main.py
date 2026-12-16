import argparse
import sys
from pathlib import Path

import uvicorn


PROJECT_ROOT = Path(__file__).resolve().parent.parent

if __package__ in (None, ""):
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.cli import main as check_config


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the LitScope backend API.")
    parser.add_argument(
        "--check-config",
        action="store_true",
        help="Validate local configuration without displaying secret values.",
    )
    args = parser.parse_args()

    if args.check_config:
        return check_config()

    uvicorn.run(
        "backend.api:app",
        app_dir=str(PROJECT_ROOT),
        host="127.0.0.1",
        port=8000,
        reload=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
