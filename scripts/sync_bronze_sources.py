"""Registers new BRZ_ tables as dbt sources: writes dbt_project\\models\\bronze\\_auto_sources.yml.

Every BRZ_ table in Oracle that is not described by hand in models\\bronze\\sources.yml is listed in
that generated file, so dbt (and the Rules page of the upload app) knows it. Nothing in Oracle is
changed. If Oracle cannot be reached the existing file is kept - this script never fails.

Usage:  .venv\\Scripts\\python.exe scripts\\sync_bronze_sources.py
(run_demo.ps1 runs it after the BRONZE load; the upload app runs the same code by itself.)
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "upload_app"))

from backend.auto_sources import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(ROOT / "dbt_project" / "models" / "bronze",
                  ROOT / "dbt_project" / "tests" / "business_rules", env_file=ROOT / ".env"))
