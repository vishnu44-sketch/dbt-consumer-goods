"""python -m validators <source> <file>  -> prints the check result as JSON.

The source is looked up in Oracle (the BRZ_<SOURCE> table), with the login from the root .env.
Exit code: 0 = OK or WARNING (file can be sent), 1 = REFUSED, 2 = wrong usage or unknown source,
3 = the database could not be reached.
"""

import json
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent   # upload_app\ (makes "backend" importable)
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from backend.settings import ROOT, Settings  # noqa: E402
from backend.sources import SourcesUnavailable, make_registry  # noqa: E402

from . import validate  # noqa: E402


def main(argv: list[str], registry=None) -> int:
    if len(argv) != 2:
        print("Usage: python -m validators <source> <file>", file=sys.stderr)
        return 2
    registry = registry or make_registry(Settings(), env_file=ROOT / ".env")
    try:
        sources = registry.sources()
    except SourcesUnavailable as exc:
        print(str(exc), file=sys.stderr)
        return 3
    source = next((s for s in sources if s["id"] == argv[0]), None)
    if source is None:
        print(f"Unknown source '{argv[0]}'. Known sources: {', '.join(s['id'] for s in sources)}",
              file=sys.stderr)
        return 2
    result = validate(source, Path(argv[1]))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 1 if result["status"] == "REFUSED" else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
