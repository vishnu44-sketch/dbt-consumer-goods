"""Validator tests: one small Excel file per scenario, built inside the test.

The sources come from a fake Oracle data dictionary (tests/conftest.py fake_bronze_tables), except
the real-files test, which uses the real Oracle metadata if the database can be reached."""

import json
import subprocess
import sys

import pytest

from tests.conftest import (REAL_INPUT_DIR, SOURCE_IDS, UPLOAD_APP, batch_rows, fake_sources,
                            make_source_registry, product_rows, sales_rows)

import validators

SOURCES = fake_sources()


class _Source:
    """products.validate(path) -> the generic check against the fake BRZ_PRODUCTS metadata."""

    def __init__(self, source_id):
        self.source_id = source_id

    def validate(self, path):
        return validators.validate(SOURCES[self.source_id], path)


products = _Source("products")
production_batches = _Source("production_batches")
sales_orders = _Source("sales_orders")


def checks(issues):
    return {i["check"] for i in issues}


# ---------------------------------------------------------------- source definitions

def test_every_column_is_required_and_has_a_simple_type():
    assert sorted(SOURCES) == sorted(SOURCE_IDS)
    for sid, src in SOURCES.items():
        assert src["id"] == sid and src["format"] == "xlsx" and src["name"] and src["description"]
        for c in src["columns"]:
            assert c["type"] in {"text", "number", "date"}
            assert c["required"] is True
            assert "pattern" not in c
            assert c["name"] != "loaded_at"


def test_validate_needs_a_source_definition(make_xlsx):
    with pytest.raises(ValueError):
        validators.validate("products", make_xlsx("p.xlsx", product_rows(3)))


# ---------------------------------------------------------------- good files

def test_good_products_file_is_ok(make_xlsx):
    result = products.validate(make_xlsx("products.xlsx", product_rows(30)))
    assert result["status"] == "OK", result
    assert result["errors"] == [] and result["warnings"] == []
    cols = result["columns"]
    assert cols["missing"] == [] and cols["extra"] == []
    assert cols["matched"] == cols["expected"]
    summary = result["summary"]
    assert summary["rows"] == 30
    assert summary["min_date"] is None and summary["max_date"] is None
    assert len(summary["preview"]) == 10
    assert summary["preview"][0]["sku_id"] == "SKU001"
    json.dumps(result)  # JSON-safe


def test_good_batches_file_has_date_range_and_iso_preview(make_xlsx):
    result = production_batches.validate(make_xlsx("b.xlsx", batch_rows(30)))
    assert result["status"] == "OK", result
    assert result["summary"]["min_date"] == "2025-01-02"
    assert result["summary"]["max_date"] == "2025-01-31"
    assert result["summary"]["preview"][0]["mfg_date"] == "2025-01-02"
    json.dumps(result)


def test_blank_ship_date_is_fine_and_null_in_preview(make_xlsx):
    rows = sales_rows(30)
    rows[0]["ship_date"] = None
    result = sales_orders.validate(make_xlsx("s.xlsx", rows))
    assert result["status"] == "OK", result
    assert result["summary"]["preview"][0]["ship_date"] is None


# ---------------------------------------------------------------- columns

def test_missing_column_is_refused(make_xlsx):
    rows = product_rows(30)
    for r in rows:
        del r["mrp"]
    result = products.validate(make_xlsx("p.xlsx", rows))
    assert result["status"] == "REFUSED"
    assert result["columns"]["missing"] == ["mrp"]
    assert any("mrp" in e["message"] and e["check"] == "header" for e in result["errors"])


def test_renamed_column_is_refused_with_rename_hint(make_xlsx):
    rows = [{("SKU ID" if k == "sku_id" else k): v for k, v in r.items()} for r in product_rows(30)]
    result = products.validate(make_xlsx("p.xlsx", rows))
    assert result["status"] == "REFUSED"
    assert result["columns"]["missing"] == ["sku_id"]
    assert "SKU ID" in result["columns"]["extra"]
    assert any("'SKU ID' looks like 'sku_id'" in e["message"] for e in result["errors"])


def test_extra_column_is_only_a_warning(make_xlsx):
    rows = product_rows(30)
    for r in rows:
        r["notes"] = "hello"
    result = products.validate(make_xlsx("p.xlsx", rows))
    assert result["status"] == "WARNING"
    assert result["columns"]["extra"] == ["notes"]
    assert any("notes" in w["message"] for w in result["warnings"])


# ---------------------------------------------------------------- values that break the load

def test_bad_date_text_is_refused_with_excel_row_number(make_xlsx):
    rows = batch_rows(30)
    rows[4]["mfg_date"] = "not a date"
    result = production_batches.validate(make_xlsx("b.xlsx", rows))
    assert result["status"] == "REFUSED"
    err = next(e for e in result["errors"] if e["check"] == "date_format")
    assert err["row"] == 6 and err["column"] == "mfg_date"
    assert "Row 6" in err["message"] and "not a date" in err["message"]


def test_non_numeric_number_is_refused(make_xlsx):
    rows = product_rows(30)
    rows[12]["mrp"] = "abc"
    result = products.validate(make_xlsx("p.xlsx", rows))
    assert result["status"] == "REFUSED"
    err = next(e for e in result["errors"] if e["check"] == "number_format")
    assert err["row"] == 14 and err["column"] == "mrp"
    assert err["message"] == "Row 14: 'abc' in mrp is not a number"


def test_text_longer_than_oracle_column_is_refused(make_xlsx):
    rows = product_rows(30)
    rows[0]["product_name"] = "x" * 101  # VARCHAR2(100)
    result = products.validate(make_xlsx("p.xlsx", rows))
    assert result["status"] == "REFUSED"
    assert "text_length" in checks(result["errors"])
    err = next(e for e in result["errors"] if e["check"] == "text_length")
    assert err["row"] == 2 and err["column"] == "product_name" and "the limit is 100" in err["message"]


def test_number_too_large_for_precision_is_refused(make_xlsx):
    rows = product_rows(30)
    rows[3]["mrp"] = 12345678901.5          # NUMBER(12,2): at most 10 digits before the point
    rows[4]["shelf_life_days"] = 1234567    # NUMBER(6)
    result = products.validate(make_xlsx("p.xlsx", rows))
    assert result["status"] == "REFUSED"
    errs = {(e["row"], e["column"]) for e in result["errors"] if e["check"] == "number_format"}
    assert errs == {(5, "mrp"), (6, "shelf_life_days")}
    assert all("too large" in e["message"] for e in result["errors"])


def test_number_within_precision_is_ok(make_xlsx):
    rows = product_rows(30)
    rows[3]["mrp"] = 9999999999.99
    rows[4]["shelf_life_days"] = 999999
    assert products.validate(make_xlsx("p.xlsx", rows))["status"] == "OK"


def test_many_errors_are_grouped_to_twenty_plus_more(make_xlsx):
    rows = product_rows(300)
    for i in range(25):
        rows[i * 10]["mrp"] = "abc"
    result = products.validate(make_xlsx("p.xlsx", rows))
    assert result["status"] == "REFUSED"
    items = [e for e in result["errors"] if e["check"] == "number_format"]
    assert len(items) == 21
    assert items[-1]["row"] is None and items[-1]["message"] == "... and 5 more rows"


def test_text_in_number_column_is_refused_even_for_one_row(make_xlsx):
    rows = sales_rows(30)
    rows[9]["qty"] = "ten"
    result = sales_orders.validate(make_xlsx("s.xlsx", rows))
    assert result["status"] == "REFUSED"
    assert result["warnings"] == []
    err = next(e for e in result["errors"] if e["check"] == "number_format")
    assert err["row"] == 11 and err["column"] == "qty" and "Row 11" in err["message"]


def test_case_or_space_difference_in_header_is_refused(make_xlsx):
    rows = [{("SKU_ID" if k == "sku_id" else " mrp " if k == "mrp" else k): v for k, v in r.items()}
            for r in product_rows(30)]
    result = products.validate(make_xlsx("p.xlsx", rows))
    assert result["status"] == "REFUSED"
    assert sorted(result["columns"]["missing"]) == ["mrp", "sku_id"]
    messages = " | ".join(e["message"] for e in result["errors"])
    assert "'SKU_ID' looks like 'sku_id' - rename it to exactly 'sku_id'" in messages
    assert "' mrp ' looks like 'mrp'" in messages


# ---------------------------------------------------------------- metadata warnings only

def test_column_order_difference_is_only_a_warning(make_xlsx):
    cols = list(product_rows(1)[0])
    reordered = [cols[2], cols[0], cols[1]] + cols[3:]
    result = products.validate(make_xlsx("p.xlsx", product_rows(30), columns=reordered))
    assert result["status"] == "WARNING", result
    assert result["errors"] == []
    assert [w["check"] for w in result["warnings"]] == ["column_order"]
    assert result["warnings"][0]["message"] == ("Columns are in a different order - this is fine, "
                                                "the pipeline reads them by name")
    assert result["columns"]["missing"] == [] and result["columns"]["extra"] == []


def test_row_level_data_quality_is_not_checked(make_xlsx):
    """Bad codes, blanks, duplicate rows/keys and ambiguous dates are left to dbt silver."""
    rows = product_rows(30)
    for i in range(10):                    # a third of the rows: 'Yes' instead of Y
        rows[i]["is_active"] = "Yes"
    rows[2]["product_name"] = None         # blank required values
    rows[5]["sku_id"] = None
    rows[6]["category"] = "   "
    rows[7]["sku_id"] = "bad id"           # pattern mismatch
    rows.append(dict(rows[3]))             # exact duplicate row
    rows.append(dict(rows[8], product_name="Other"))   # duplicate key
    result = products.validate(make_xlsx("p.xlsx", rows))
    assert result["status"] == "OK", result
    assert result["errors"] == [] and result["warnings"] == []
    assert result["summary"]["rows"] == 32

    srows = sales_rows(30)
    srows[0]["order_date"] = "03/04/2025"  # day/month could be swapped
    srows.append(dict(srows[1]))
    result = sales_orders.validate(make_xlsx("s.xlsx", srows))
    assert result["status"] == "OK", result
    assert result["warnings"] == []


# ---------------------------------------------------------------- wrong / broken files

def test_csv_renamed_to_xlsx_is_refused(tmp_path):
    path = tmp_path / "products.xlsx"
    path.write_text("sku_id,product_name\nSKU001,Soap\n", encoding="utf-8")
    result = products.validate(path)
    assert result["status"] == "REFUSED"
    assert "file_type" in checks(result["errors"])
    json.dumps(result)


def test_old_xls_or_password_protected_is_refused(tmp_path):
    path = tmp_path / "products.xlsx"
    path.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 512)
    result = products.validate(path)
    assert result["status"] == "REFUSED"
    assert any("password" in e["message"].lower() for e in result["errors"])


def test_damaged_zip_is_refused(tmp_path):
    path = tmp_path / "products.xlsx"
    path.write_bytes(b"PK\x03\x04" + b"garbage" * 50)
    result = products.validate(path)
    assert result["status"] == "REFUSED"


def test_wrong_extension_is_refused(make_xlsx, tmp_path):
    good = make_xlsx("p.xlsx", product_rows(5))
    renamed = tmp_path / "p.csv"
    renamed.write_bytes(good.read_bytes())
    result = products.validate(renamed)
    assert result["status"] == "REFUSED"
    assert "file_type" in checks(result["errors"])


def test_zero_byte_file_is_refused(tmp_path):
    path = tmp_path / "products.xlsx"
    path.write_bytes(b"")
    result = products.validate(path)
    assert result["status"] == "REFUSED"
    assert "empty_file" in checks(result["errors"])


def test_header_only_file_is_refused(make_xlsx):
    path = make_xlsx("p.xlsx", [], columns=list(product_rows(1)[0]))
    result = products.validate(path)
    assert result["status"] == "REFUSED"
    assert "empty_file" in checks(result["errors"])
    assert result["summary"]["rows"] == 0


def test_too_big_file_is_refused(make_xlsx, monkeypatch):
    from validators import common
    path = make_xlsx("p.xlsx", product_rows(5))
    monkeypatch.setattr(common, "MAX_FILE_BYTES", 100)
    result = products.validate(path)
    assert result["status"] == "REFUSED"
    assert "file_size" in checks(result["errors"])


# ---------------------------------------------------------------- the real demo files

def real_file(source_id):
    """input_data/<source>.xlsx, or the newest archived copy if it is not there right now."""
    path = REAL_INPUT_DIR / f"{source_id}.xlsx"
    if path.exists():
        return path
    archived = sorted((REAL_INPUT_DIR / "archive").glob(f"*{source_id}.xlsx"))
    return archived[-1] if archived else None


@pytest.fixture(scope="module")
def real_sources():
    """The sources from the REAL Oracle metadata (skipped if Oracle cannot be reached)."""
    from backend.settings import ROOT, Settings
    from backend.sources import SourcesUnavailable, make_registry

    registry = make_registry(Settings(), env_file=ROOT / ".env")
    try:
        return {s["id"]: s for s in registry.sources()}
    except SourcesUnavailable as exc:
        pytest.skip(f"Oracle not reachable: {exc}")


@pytest.mark.parametrize("source_id", SOURCE_IDS)
def test_real_input_files_are_ok_without_warnings(source_id, real_sources):
    path = real_file(source_id)
    if path is None:
        pytest.skip(f"no {source_id}.xlsx in input_data")
    assert source_id in real_sources, f"BRZ_{source_id.upper()} not found in Oracle"
    result = validators.validate(real_sources[source_id], path)   # read only, the file is not changed
    assert result["status"] == "OK", (result["errors"], result["warnings"])
    assert result["errors"] == [] and result["warnings"] == []
    assert result["summary"]["rows"] > 0


# ---------------------------------------------------------------- CLI

def test_cli_prints_result_json(make_xlsx, capsys):
    from validators.__main__ import main

    path = make_xlsx("p.xlsx", product_rows(12))
    assert main(["products", str(path)], registry=make_source_registry()) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "OK"
    assert out["summary"]["rows"] == 12


def test_cli_unknown_source_and_refused_file(make_xlsx, capsys):
    from validators.__main__ import main

    path = make_xlsx("p.xlsx", [{"sku_id": "SKU001"}])
    assert main(["nope", str(path)], registry=make_source_registry()) == 2
    assert "Unknown source 'nope'" in capsys.readouterr().err
    assert main(["products", str(path)], registry=make_source_registry()) == 1


def test_cli_database_down(make_xlsx, capsys):
    from validators.__main__ import main

    registry = make_source_registry()
    registry.provider.down = True
    assert main(["products", str(make_xlsx("p.xlsx", product_rows(3)))], registry=registry) == 3
    assert "Could not read the upload sources" in capsys.readouterr().err


def test_cli_usage(tmp_path):
    proc = subprocess.run([sys.executable, "-m", "validators"], cwd=UPLOAD_APP,
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 2 and "Usage" in proc.stderr
