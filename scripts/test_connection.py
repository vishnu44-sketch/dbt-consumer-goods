"""Check that the Oracle login in .env works. Never prints the password."""

import os
import sys
from pathlib import Path

import oracledb
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

required = ["ORACLE_HOST", "ORACLE_PORT", "ORACLE_SERVICE", "ORACLE_USER", "ORACLE_PASSWORD"]
missing = [k for k in required if not os.getenv(k)]
if missing:
    sys.exit(f"Missing in .env: {', '.join(missing)}")

host, port, service = os.environ["ORACLE_HOST"], os.environ["ORACLE_PORT"], os.environ["ORACLE_SERVICE"]
user = os.environ["ORACLE_USER"]
print(f"Connecting to {host}:{port}/{service} as {user} ...")

try:
    conn = oracledb.connect(user=user, password=os.environ["ORACLE_PASSWORD"],
                            dsn=f"{host}:{port}/{service}", tcp_connect_timeout=15)
except oracledb.Error as e:
    sys.exit(f"FAILED: {e}")

with conn, conn.cursor() as cur:
    print("SUCCESS - connected.\n")
    cur.execute("SELECT banner FROM v$version WHERE ROWNUM = 1")
    print("Database version :", cur.fetchone()[0])
    cur.execute("SELECT SYS_CONTEXT('USERENV','SESSION_USER'), SYS_CONTEXT('USERENV','CURRENT_SCHEMA') FROM dual")
    session_user, schema = cur.fetchone()
    print("Logged in as     :", session_user)
    print("Current schema   :", schema)
    cur.execute("SELECT COUNT(*) FROM user_tables")
    print("Tables in schema :", cur.fetchone()[0])
    cur.execute("SELECT privilege FROM session_privs WHERE privilege IN "
                "('CREATE SESSION','CREATE TABLE','CREATE VIEW','UNLIMITED TABLESPACE') ORDER BY 1")
    privs = [r[0] for r in cur.fetchall()]
    print("Key privileges   :", ", ".join(privs) or "(none found)")
    cur.execute("SELECT tablespace_name, max_bytes FROM user_ts_quotas")
    quotas = cur.fetchall()
    if quotas:
        for ts, mx in quotas:
            print(f"Tablespace quota : {ts} = {'unlimited' if mx == -1 else f'{mx/1024/1024:.0f} MB'}")
    print()
    # Every dbt model is built as a table (+materialized: table), so CREATE VIEW is not needed.
    if "CREATE TABLE" in privs:
        print("OK: this user can create the BRZ (bronze) tables and the dbt tables.")
    else:
        print("ERROR: CREATE TABLE privilege is needed for the demo.")
