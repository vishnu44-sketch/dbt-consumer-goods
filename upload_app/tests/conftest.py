"""Shared helpers: small sample Excel files are built on the fly in tmp folders."""

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

UPLOAD_APP = Path(__file__).resolve().parent.parent
ROOT = UPLOAD_APP.parent
if str(UPLOAD_APP) not in sys.path:
    sys.path.insert(0, str(UPLOAD_APP))

REAL_INPUT_DIR = ROOT / "input_data"
SOURCE_IDS = ["products", "distributors", "production_batches", "inventory", "sales_orders"]


def product_rows(n=30):
    return [{
        "sku_id": f"SKU{i:03d}",
        "product_name": f"Product {i}",
        "category": ["Personal Care", "Home Care", "Food & Beverages"][i % 3],
        "pack_size": "100 g",
        "mrp": 10 + i,
        "shelf_life_days": 365,
        "is_active": "Y",
    } for i in range(1, n + 1)]


def batch_rows(n=30):
    start = datetime(2025, 1, 1)
    return [{
        "batch_id": f"BAT{i:05d}",
        "plant_id": "PL01",
        "sku_id": f"SKU{i % 50 + 1:03d}",
        "mfg_date": start + timedelta(days=i),
        "expiry_date": start + timedelta(days=i + 365),
        "qty_produced": 1000 + i,
        "qty_rejected": 5,
    } for i in range(1, n + 1)]


def sales_rows(n=30):
    start = datetime(2025, 3, 1)
    return [{
        "order_id": f"SO{i:06d}",
        "line_no": 1,
        "distributor_id": "DIS001",
        "sku_id": "SKU001",
        "order_date": start + timedelta(days=i),
        "ship_date": start + timedelta(days=i + 2),
        "qty": 10 * i,
        "unit_price": 25.5,
        "discount_pct": 5,
    } for i in range(1, n + 1)]


def write_xlsx(path, rows, columns=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows, columns=columns)
    df.to_excel(path, index=False)
    return path


@pytest.fixture
def make_xlsx(tmp_path):
    """make_xlsx("name.xlsx", rows, columns=None) -> path of a new Excel file in tmp_path."""
    def _make(name, rows, columns=None):
        return write_xlsx(tmp_path / name, rows, columns)
    return _make


# ---------------------------------------------------------------- users (in memory, no Oracle)

import backend.passwords as _passwords  # noqa: E402

_passwords.ROUNDS = 4          # cheap bcrypt hashes: the tests create many users

# username -> (role, password) of the users every API test starts with
TEST_USERS = {
    "admin": ("admin", "admin-pass-1"),
    "alice": ("uploader", "alice-pass-1"),
    "viewer": ("viewer", "viewer-pass-1"),
}


def make_user_store():
    """A MemoryUserStore with the TEST_USERS in it."""
    from backend.user_store import MemoryUserStore

    store = MemoryUserStore()
    for username, (role, password) in TEST_USERS.items():
        store.create(username=username, full_name=username.title(), role=role,
                     password_hash=_passwords.hash_password(password), created_by="test")
    return store


# ---------------------------------------------------------------- upload sources (fake Oracle data dictionary)

def fake_bronze_tables():
    """The 5 demo BRZ_ tables as USER_TAB_COLUMNS describes them (LOADED_AT included)."""
    from backend.sources import column_meta as c, table_meta as t

    loaded = c("LOADED_AT", "TIMESTAMP(6)", scale=6, char_used=None)
    return [
        t("BRZ_PRODUCTS", [c("SKU_ID", "VARCHAR2", 20), c("PRODUCT_NAME", "VARCHAR2", 100),
                           c("CATEGORY", "VARCHAR2", 50), c("PACK_SIZE", "VARCHAR2", 30),
                           c("MRP", "NUMBER", precision=12, scale=2),
                           c("SHELF_LIFE_DAYS", "NUMBER", precision=6, scale=0),
                           c("IS_ACTIVE", "VARCHAR2", 10), loaded]),
        t("BRZ_DISTRIBUTORS", [c("DISTRIBUTOR_ID", "VARCHAR2", 20), c("DISTRIBUTOR_NAME", "VARCHAR2", 100),
                               c("REGION", "VARCHAR2", 20), c("CITY", "VARCHAR2", 50),
                               c("EMAIL", "VARCHAR2", 150), c("IS_ACTIVE", "VARCHAR2", 10), loaded]),
        t("BRZ_PRODUCTION_BATCHES", [c("BATCH_ID", "VARCHAR2", 20), c("PLANT_ID", "VARCHAR2", 10),
                                     c("SKU_ID", "VARCHAR2", 20), c("MFG_DATE", "DATE"),
                                     c("EXPIRY_DATE", "DATE"),
                                     c("QTY_PRODUCED", "NUMBER", precision=12, scale=0),
                                     c("QTY_REJECTED", "NUMBER", precision=12, scale=0), loaded]),
        t("BRZ_INVENTORY", [c("WAREHOUSE_ID", "VARCHAR2", 10), c("SKU_ID", "VARCHAR2", 20),
                            c("BATCH_ID", "VARCHAR2", 20), c("SNAPSHOT_DATE", "DATE"),
                            c("QTY_ON_HAND", "NUMBER", precision=12, scale=0), loaded]),
        t("BRZ_SALES_ORDERS", [c("ORDER_ID", "VARCHAR2", 20), c("LINE_NO", "NUMBER", precision=6, scale=0),
                               c("DISTRIBUTOR_ID", "VARCHAR2", 20), c("SKU_ID", "VARCHAR2", 20),
                               c("ORDER_DATE", "DATE"), c("SHIP_DATE", "DATE"),
                               c("QTY", "NUMBER", precision=12, scale=0),
                               c("UNIT_PRICE", "NUMBER", precision=12, scale=2),
                               c("DISCOUNT_PCT", "NUMBER", precision=5, scale=2), loaded]),
    ]


def make_source_registry(tables=None, manifest_path=None):
    """A SourceRegistry over a MemoryMetadataProvider (no Oracle). registry.provider is the fake."""
    from backend.sources import MemoryMetadataProvider, SourceRegistry

    provider = MemoryMetadataProvider(fake_bronze_tables() if tables is None else tables)
    return SourceRegistry(provider, manifest_path=manifest_path)


def fake_sources():
    """The 5 demo sources as the app builds them from fake_bronze_tables()."""
    from backend.sources import build_sources

    return {s["id"]: s for s in build_sources(fake_bronze_tables())}
