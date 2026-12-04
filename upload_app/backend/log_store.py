"""Upload log: Oracle table UPLOAD_LOG (real app) or an in-memory list (tests / no database).

Only the UPLOAD_LOG table is ever created here (if it does not exist yet). It is never dropped,
and no other table is touched.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime

log = logging.getLogger("upload_app.log_store")

TABLE = "UPLOAD_LOG"

CREATE_SQL = f"""
CREATE TABLE {TABLE} (
    ID            NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    SOURCE        VARCHAR2(50),
    ORIGINAL_NAME VARCHAR2(255),
    STORED_NAME   VARCHAR2(255),
    ARCHIVED_AS   VARCHAR2(255),
    UPLOADED_BY   VARCHAR2(100),
    UPLOADED_AT   TIMESTAMP DEFAULT SYSTIMESTAMP,
    ROW_COUNT     NUMBER,
    STATUS        VARCHAR2(20),
    FILE_HASH     VARCHAR2(64),
    RESULT_JSON   CLOB
)"""


def oracle_connect(tries: int = 3, retry_seconds: float = 3):
    """Open an Oracle connection with the login from the environment (root .env), retrying a few times."""
    import oracledb

    required = ["ORACLE_HOST", "ORACLE_PORT", "ORACLE_SERVICE", "ORACLE_USER", "ORACLE_PASSWORD"]
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        raise RuntimeError(f"Oracle login missing in .env: {', '.join(missing)}")
    dsn = f"{os.environ['ORACLE_HOST']}:{os.environ['ORACLE_PORT']}/{os.environ['ORACLE_SERVICE']}"
    last = None
    for attempt in range(1, tries + 1):
        try:
            return oracledb.connect(user=os.environ["ORACLE_USER"], password=os.environ["ORACLE_PASSWORD"],
                                    dsn=dsn, tcp_connect_timeout=15)
        except oracledb.Error as exc:     # e.g. DPY-6005 when the AWS server is slow to answer
            last = exc
            log.warning("Oracle connect attempt %d/%d failed: %s", attempt, tries, str(exc).splitlines()[0])
            if attempt < tries:
                time.sleep(retry_seconds)
    raise last


def _cut(value: str | None, n: int) -> str | None:
    return value if value is None or len(value) <= n else value[: n - 3] + "..."


class MemoryLogStore:
    """Same interface as OracleLogStore, kept in a list. Used by the tests (and UPLOAD_LOG_STORE=memory)."""

    def __init__(self):
        self.rows: list[dict] = []
        self._lock = threading.Lock()

    def init(self) -> None:
        pass

    def add(self, *, source, original_name, stored_name, archived_as, uploaded_by, row_count,
            status, file_hash, result_json) -> int:
        with self._lock:
            row = {"id": len(self.rows) + 1, "source": source, "original_name": original_name,
                   "stored_name": stored_name, "archived_as": archived_as, "uploaded_by": uploaded_by,
                   "uploaded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                   "row_count": row_count, "status": status, "file_hash": file_hash,
                   "result_json": result_json}
            self.rows.append(row)
            return row["id"]

    def recent(self, limit: int) -> list[dict]:
        keys = ("id", "source", "original_name", "stored_name", "uploaded_by", "uploaded_at",
                "row_count", "status")
        return [{k: r[k] for k in keys} for r in reversed(self.rows)][:limit]


class OracleLogStore:
    """UPLOAD_LOG in Oracle. Login comes from the root .env (via environment variables)."""

    CONNECT_TRIES = 3
    RETRY_SECONDS = 3

    def __init__(self, env_file=None):
        if env_file is not None:
            from dotenv import load_dotenv
            load_dotenv(env_file)          # does not override variables already set
        self._ready = False
        self._lock = threading.Lock()

    def _connect(self):
        return oracle_connect(self.CONNECT_TRIES, self.RETRY_SECONDS)

    def init(self) -> None:
        """Create UPLOAD_LOG if it does not exist yet."""
        with self._lock:
            if self._ready:
                return
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM user_tables WHERE table_name = :t", t=TABLE)
                if cur.fetchone()[0] == 0:
                    try:
                        cur.execute(CREATE_SQL)
                        log.info("Created table %s", TABLE)
                    except Exception as exc:
                        if "ORA-00955" not in str(exc):   # created meanwhile by someone else: fine
                            raise
            self._ready = True

    def add(self, *, source, original_name, stored_name, archived_as, uploaded_by, row_count,
            status, file_hash, result_json) -> int:
        import oracledb

        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            new_id = cur.var(oracledb.DB_TYPE_NUMBER)
            cur.setinputsizes(result_json=oracledb.DB_TYPE_CLOB)
            cur.execute(f"""
                INSERT INTO {TABLE} (SOURCE, ORIGINAL_NAME, STORED_NAME, ARCHIVED_AS, UPLOADED_BY,
                                     ROW_COUNT, STATUS, FILE_HASH, RESULT_JSON)
                VALUES (:source, :original_name, :stored_name, :archived_as, :uploaded_by,
                        :row_count, :status, :file_hash, :result_json)
                RETURNING ID INTO :new_id""",
                source=source, original_name=_cut(original_name, 255), stored_name=_cut(stored_name, 255),
                archived_as=_cut(archived_as, 255), uploaded_by=_cut(uploaded_by, 100),
                row_count=row_count, status=status, file_hash=file_hash, result_json=result_json,
                new_id=new_id)
            conn.commit()
            value = new_id.getvalue()
            return int(value[0] if isinstance(value, list) else value)

    def recent(self, limit: int) -> list[dict]:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(f"""
                SELECT ID, SOURCE, ORIGINAL_NAME, STORED_NAME, UPLOADED_BY, UPLOADED_AT, ROW_COUNT, STATUS,
                       TO_CHAR(SYSTIMESTAMP, 'TZH:TZM')
                FROM {TABLE}
                ORDER BY UPLOADED_AT DESC, ID DESC
                FETCH FIRST :n ROWS ONLY""", n=limit)
            out = []
            for id_, source, original, stored, by, at, rows, status, tz in cur.fetchall():
                # UPLOADED_AT is the DB server's local time (SYSTIMESTAMP); add its offset so browsers
                # show the right local time.
                out.append({"id": int(id_), "source": source, "original_name": original,
                            "stored_name": stored, "uploaded_by": by,
                            "uploaded_at": at.isoformat(timespec="seconds") + tz if at else None,
                            "row_count": int(rows or 0), "status": status})
            return out
