"""File checks for the upload sources. There is no code per source any more: the sources are the
BRZ_ tables in Oracle (backend/sources.py) and one generic check (common.py) compares a file
with the columns of its table.

    import validators
    validators.validate(source_dict, "some_file.xlsx")   # -> CheckResult dict
    python -m validators products some_file.xlsx         # looks the source up in Oracle
"""

from .common import file_sha256, run_validation  # noqa: F401  (re-exported)


def validate(source: dict, path) -> dict:
    """Check one file against one source definition (a dict from backend.sources)."""
    if not isinstance(source, dict) or not source.get("columns"):
        raise ValueError("validate() needs a source definition with columns")
    return run_validation(path, source)
