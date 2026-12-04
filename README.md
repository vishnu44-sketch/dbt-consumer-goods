# dbt on Oracle - Consumer Goods Demo

This demo shows **dbt** on an **Oracle** database. The data comes from a company
that **makes consumer goods** (FMCG): soap, shampoo, detergent, biscuits and drinks.
The company makes products in plants, keeps stock in warehouses and sells to distributors.

## What the demo shows

```
 5 Excel files  --(Python)-->  BRONZE  --(dbt)-->  SILVER  --(dbt)-->  GOLD
 input_data\                   BRZ_*               SLV_*               DIM_* / FCT_* / RPT_*
                               raw data,           good rows,          tables for reports
                               bad rows included   bad rows go to
                                                   SLV_*_REJECTED
```

1. **Load** - Python loads the 5 Excel files into `BRZ_*` tables, exactly as they are.
   It keeps the table structure from the database: each table is emptied and reloaded (never dropped).
   Any `BRZ_` table with a matching file (`BRZ_<X>` <- `input_data\<x>.xlsx`) is loaded automatically.
   The files have **bad rows put in on purpose** (wrong quantity, wrong dates, unknown products ...).
2. **Clean** - dbt builds the `SLV_*` tables. Bad rows are repaired, or moved to a
   `SLV_*_REJECTED` table with the reason (see [Rejected rows](#rejected-rows-error-tables)).
3. **Report** - dbt builds dimensions, facts and report tables (`DIM_*`, `FCT_*`, `RPT_*`).
4. **Test** - dbt tests every layer:
   - the simple checks on **Bronze** (`not_null`, `unique`, ...) only **warn**: they count the bad rows that arrived;
   - tests on **Silver** and **Gold** **must pass**: the clean data can be trusted.
5. **Document** - `dbt docs` makes a website with all tables, columns and a **lineage graph**.

All tables are in **one Oracle schema** (the user in `.env`). The layer is shown by the table name prefix.

## Layers and tables

| Layer | Prefix | Tables | Built by |
|---|---|---|---|
| Bronze | `BRZ_` | `BRZ_PRODUCTS`, `BRZ_DISTRIBUTORS`, `BRZ_PRODUCTION_BATCHES`, `BRZ_INVENTORY`, `BRZ_SALES_ORDERS` | Python (`scripts\load_excel_to_bronze.py`) |
| Silver - good rows | `SLV_` | `SLV_PRODUCTS`, `SLV_DISTRIBUTORS`, `SLV_PRODUCTION_BATCHES`, `SLV_INVENTORY`, `SLV_SALES_ORDERS` | dbt |
| Silver - rejected rows | `SLV_..._REJECTED` | `SLV_PRODUCTS_REJECTED`, `SLV_DISTRIBUTORS_REJECTED`, `SLV_PRODUCTION_BATCHES_REJECTED`, `SLV_INVENTORY_REJECTED`, `SLV_SALES_ORDERS_REJECTED` | dbt |
| Gold - dimensions | `DIM_` | `DIM_DATE`, `DIM_PRODUCT`, `DIM_DISTRIBUTOR` | dbt |
| Gold - facts | `FCT_` | `FCT_SALES`, `FCT_PRODUCTION`, `FCT_INVENTORY` | dbt |
| Gold - reports | `RPT_` | `RPT_MONTHLY_SALES`, `RPT_PRODUCTION_YIELD`, `RPT_NEAR_EXPIRY_STOCK`, `RPT_TOP_PRODUCTS` | dbt |

Reports:

- `RPT_MONTHLY_SALES` - orders, units, gross and net sales per month, region and category
- `RPT_PRODUCTION_YIELD` - produced and rejected quantity, yield % per month, plant and category
- `RPT_NEAR_EXPIRY_STOCK` - stock that expires soon (default: within 30 days)
- `RPT_TOP_PRODUCTS` - the 10 best selling products

## Business rules

Each rule has an ID. The dbt tests have the same ID in their name, for example
`R001_sales_qty_greater_than_0_bronze` (raw data) and `R001_sales_qty_greater_than_0_silver` (clean data).

| Rule | Rule text | Table | Bad rows planted |
|---|---|---|---|
| R001 | Sales quantity must be greater than 0 | sales orders | 10 |
| R002 | Expiry date must be after the manufacturing date | production batches | 10 |
| R003 | Ship date must not be before the order date | sales orders | 10 |
| R004 | Unit price must not be above the MRP (maximum retail price) | sales orders | 10 |
| R005 | Rejected quantity must not be above the produced quantity | production batches | 10 |
| R006 | The SKU (product code) must exist in the products file | sales orders, inventory | 15 |

Rules R001-R006 are tested twice:

- on **Bronze** (`*_bronze.sql`, 7 tests): the raw data as it arrived. These tests only **warn** and
  show the bad rows, for example `WARN 10 bad rows`;
- on **Silver** (`*_silver.sql`, 8 tests): a row that breaks a rule is moved to a `SLV_*_REJECTED` table
  (see [Rejected rows](#rejected-rows-error-tables)), so the test on the clean table must **PASS**.

Result after a run, per rule: **Bronze test** (bad rows found in the raw data), **Rejected rows**
(counted in the `SLV_*_REJECTED` tables) and **Silver test** (PASS = no bad row is left in the clean table).

**Where the rules live:** `dbt_project\tests\business_rules\`, one SQL file per rule
(a dbt *singular test*). The file name is the test name. The query returns the **bad rows**:
0 rows = PASS. Simple checks (`not_null`, `unique`, ...) stay in the YAML files.

```sql
-- rule_id: R001
-- layer: silver
-- table: slv_sales_orders
-- column: qty
-- description: Quantity on a sales order line must be greater than 0
-- severity: error
-- rule_type: custom
-- created_by: system
{{ config(severity='error', tags=['business_rule']) }}
-- Returns the BAD rows. 0 rows = PASS.
select order_id, line_no, qty
from {{ ref('slv_sales_orders') }}
where not (qty > 0)
```

The silver rules have `severity` error: they must pass on the clean data.
The bronze rules have the same header with `layer: bronze`, read `{{ source('bronze', 'brz_...') }}` and
have `severity` warn (so does a rule added in the upload app on a Bronze table).
Run only the business rules: `.\run_dbt.ps1 test --select tag:business_rule`

**Add a rule in OpenMetadata:** open the table at http://localhost:8591 -> **Data Observability** -> **Add** ->
**Test Case**. Supported types: *Column Values To Be Not Null*, *To Be Unique*, *To Be Between* (Min / Max),
*To Be In Set* (Allowed Values) and *Custom SQL Query* (one `SELECT` that returns the bad rows, Strategy `ROWS`).
The next `.\run_dbt.ps1 test` (or `.\run_demo.ps1`) writes it as a rule file here (`R014_...`, `created_by: openmetadata`),
deletes the original test case and shows the dbt rule with its result in OpenMetadata instead.
Other types stay in OpenMetadata untouched. Details: `openmetadata\README.md`, part 4.

Other planted problems (R007 duplicates, R008 blank email, R009 wrong Y/N value,
R010 negative stock, R011 unknown distributor) are checked by the normal dbt tests
(`unique`, `not_null`, `accepted_values`, `relationships` ...).

**All planted bad rows are listed in `input_data\planted_issues.csv`**
(file, Excel row number, column, rule, problem).

## Rejected rows (error tables)

Silver does not throw bad rows away. Every bronze table is split in two:

```
                         good rows
 BRZ_<X>  --(check)--+-->  SLV_<X>            -->  GOLD (DIM_ / FCT_ / RPT_)
                     |
                     +-->  SLV_<X>_REJECTED   (bad rows + RULE_ID + REJECT_REASON)
                         bad rows
```

This is done for products, distributors, production batches, inventory and sales orders.

A rejected table has the **same columns as the bronze table** (the raw values, as they arrived), plus:

| Column | Meaning |
|---|---|
| `RULE_ID` | the rule(s) the row breaks, for example `R001`, or `R001; R004` when it breaks more than one |
| `REJECT_REASON` | the reason in plain text; several reasons are joined with `; ` |
| `LOADED_AT` | when the row was loaded into bronze |
| `REJECTED_AT` | when dbt rejected the row |

Rule ids:

| Rule | Why the row is rejected |
|---|---|
| R000 | the key (ID) is missing |
| R001 | sales quantity is 0 or less |
| R002 | expiry date is not after the manufacturing date |
| R003 | ship date is before the order date |
| R004 | unit price is above the MRP |
| R005 | rejected quantity is above the produced quantity |
| R006 | unknown SKU (not in the products file) |
| R007 | duplicate row (one copy is kept, the extra copies are rejected) |
| R010 | negative stock |
| R011 | unknown distributor |
| R012 | inventory row of a batch that was rejected or does not exist |

Good to know:

- **Some problems are repaired, not rejected.** A blank email (R008) becomes NULL and the row stays;
  an invalid `is_active` such as `Yes` (R009) becomes `Y` and the row stays.
- **Inventory follows its batch.** When a production batch is rejected (or unknown), its inventory
  rows are rejected too, with rule R012.
- **No row is lost.** For every table: bronze rows = good rows + rejected rows.
  The dbt test `rows_balance` checks this on Silver; `test_summary.py` shows the result per table
  and `show_results.py` shows the numbers (balance check `OK`).

Look at the rejected rows in Oracle:

```sql
select rule_id, reject_reason, count(*)
from SLV_SALES_ORDERS_REJECTED
where is_deleted = 'N'          -- current rejected rows (Y = fixed since, kept for history)
group by rule_id, reject_reason;
```

## How to run

You need: Windows, Python 3.12 and an Oracle login in `.env`.

```powershell
# one time only
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# the full demo (opens the dbt docs website at the end)
.\run_demo.ps1

# do not open the docs website at the end
.\run_demo.ps1 -NoDocs
```

The Excel files are made **only when you run this separately** (not by `run_demo.ps1`).
It replaces the 5 files and `planted_issues.csv` in `input_data\`. The seed is fixed (42),
so it makes the same data every time:

```powershell
.venv\Scripts\python.exe scripts\generate_excel.py
```

If Windows blocks the script, use:
`powershell -ExecutionPolicy Bypass -File .\run_demo.ps1`

What `run_demo.ps1` does:

| Step | What happens |
|---|---|
| 1 | Checks the Oracle login (`scripts\test_connection.py`) |
| 2 | Checks the columns of every file against the database (`scripts\precheck_files.py`): Excel report + mail, see **File check before loading + mail** below. A missing column stops the demo before anything is loaded |
| 3 | Loads the Excel files into the `BRZ_*` tables (`scripts\load_excel_to_bronze.py`): keeps the table structure from the database, empties and reloads each table; any `BRZ_` table with a matching file is loaded automatically |
| - | Registers new `BRZ_` tables as dbt sources (`scripts\sync_bronze_sources.py` -> `models\bronze\_auto_sources.yml`); never stops the demo |
| 4 | `dbt run` - builds Silver and Gold, then a short run summary per table (`scripts\run_summary.py`) |
| 5 | `dbt docs generate` - documentation and lineage |
| 6 | `dbt test` - then a short summary with the business rules (`scripts\test_summary.py`) |
| 7 | Shows row counts per layer, rejected rows per rule and the first rows of the reports (`scripts\show_results.py`) |
| 8 | Sends the dbt test results to OpenMetadata (`openmetadata\push_to_openmetadata.ps1`, see `openmetadata\README.md`). Normally only the results are sent (fast); models and lineage are sent again when a test or table is new, or with `-Full`. If OpenMetadata is not running the step is only marked "skipped (OpenMetadata not running)" - it never fails the demo. Leave it out with `.\run_demo.ps1 -NoOpenMetadata` |
| - | `dbt docs serve` - the docs website on http://localhost:8081 |

If an Excel file is missing, the demo stops and tells you to run `generate_excel.py`.
The demo stops if step 1, 2, 3 or 4 fails. Test warnings and test failures do **not** stop it.
If Oracle cannot be reached (error `DPY-6005`), the step is tried once more.

### File check before loading + mail

Step 2 (`scripts\precheck_files.py`) reads only the **header row** of each file in `input_data\` and
compares it with the columns of its `BRZ_*` table in Oracle (same rule as the loader: same name,
upper/lower case ignored, `LOADED_AT` not needed).

- **All columns found** -> the pipeline continues and a **success** mail is sent:
  `Pipeline check OK - all N files match the database`.
- **A column is missing** (or the file is not a real `.xlsx`) -> the pipeline **stops, nothing is
  loaded**, and a **failure** mail is sent: `Pipeline STOPPED - k file(s) have missing columns`.
- Extra columns, a file without a `BRZ_` table, or a table without a file are only notes (no stop).

Both mails carry the Excel report `logs\precheck\file_check_report_<date_time>.xlsx`:
sheet **Summary** (one row per file) and one sheet per file (one row per database column).
Colours: **green** = found / OK, **red** = missing / FAILED, **yellow** = extra column (ignored) or no file / no table.

Run it alone: `.venv\Scripts\python.exe scripts\precheck_files.py` (exit code 0 = OK, 1 = stop).
Options: `--input-dir <folder>` checks another folder, `--no-mail` sends no mail.

Mail settings:

- The mail login is **only in `.env`**: `SMTP_USER`, `SMTP_PASSWORD`, and optional `MAIL_FROM`
  (default = `SMTP_USER`). The password is never stored in Oracle or printed.
- **Gmail**: use an **App Password** (Google account > Security > 2-Step Verification > App passwords),
  not your normal password.
- **Outlook.com / Office 365**: SMTP AUTH must be allowed for the mailbox (or use an app password).
- The provider (Gmail, Outlook, Office 365 or a custom SMTP server) and the **recipients** are managed
  in the app's **Mail** page (Oracle tables `MAIL_SETTINGS` and `MAIL_RECIPIENTS`). Each recipient
  chooses success mails, failure mails, or both.
- Every mail is also saved as an `.eml` file in `logs\mail\` (opens in Outlook). Without `SMTP_USER` /
  `SMTP_PASSWORD` the mail is **only saved there**, so the demo works without a mail account.
- A mail problem never stops or changes the pipeline result.

### Single dbt commands

`run_dbt.ps1` runs any dbt command with the login from `.env`:

```powershell
.\run_dbt.ps1 run
.\run_dbt.ps1 test
.\run_dbt.ps1 build
.\run_dbt.ps1 run --select slv_sales_orders
.\run_dbt.ps1 test --select rpt_monthly_sales
.\run_dbt.ps1 build --select models/silver   # all Silver models + their tests
.\run_dbt.ps1 docs serve --port 8081
```

After `.\run_dbt.ps1 test` you can show the summary again:
`.venv\Scripts\python.exe scripts\test_summary.py`

`.\run_dbt.ps1 test` (and `build`) also **sends the test results to OpenMetadata** by itself
(skipped when OpenMetadata is not running; switch it off with `$env:DBT_NO_OPENMETADATA = "1"`).
A plain `dbt test` does not: then run `.\openmetadata\push_to_openmetadata.ps1`.
Only the results are sent (fast way). After a change in models or descriptions run
`.\openmetadata\push_to_openmetadata.ps1 -Full` once.

### Run summary

After `.\run_dbt.ps1 run` (or `build`) a **RUN SUMMARY** is printed: one row per table with what
this run did in Oracle (`scripts\run_summary.py`). Example of a second run with the same Excel files:

```
==============================================================================
 RUN SUMMARY - dbt run (changes since 2026-11-27 11:45:40, Oracle time)
==============================================================================
  Layer            Table                            Load type  Result  New  Changed  Removed  Same
  ---------------  -------------------------------  ---------  ------  ---  -------  -------  ----
  Silver - clean   SLV_PRODUCTS                     merge      OK        0        0        0   500
  ...
  Silver - errors  SLV_SALES_ORDERS_REJECTED        merge      OK        0        0        0    50
  ...
  Gold - facts     FCT_SALES                        merge      OK        0        0        0  4950
  Gold - reports   RPT_TOP_PRODUCTS                 merge      OK        0        0        0    10

  RESULT: All 20 tables OK | took 8.0 s
==============================================================================
```

- **merge** tables (incremental): New = rows added, Changed = rows updated,
  Removed = rows marked deleted (`is_deleted = 'Y'`), Same = current rows the merge skipped.
  With `--full-refresh` the load type shows `full refresh`.
- Every table is a **merge** table now (no table is dropped and rebuilt by a normal run). Rows that
  disappear are kept with `is_deleted = 'Y'`, so readers (Power BI, queries) use `where is_deleted = 'N'`
  for the current data.
- The last line says `All N tables OK`, or which table FAILED and the first line of its error.
- The start time is taken from Oracle (its clock is not the local clock), just before dbt starts.
- To switch the summary off: `$env:DBT_NO_SUMMARY = "1"`.

After a plain `dbt run` (without `run_dbt.ps1`), from `dbt_project\`:
`..\.venv\Scripts\python.exe ..\scripts\run_summary.py` - without `--since` it shows the
row totals only (no New / Changed / Removed).

## Folder layout

```
input_data\                  5 Excel files + planted_issues.csv (the bad rows, on purpose)
scripts\
  generate_excel.py          makes the 5 Excel files and planted_issues.csv
  test_connection.py         checks the Oracle login
  load_excel_to_bronze.py    Excel -> BRZ_* tables (structure from the database; empties and reloads;
                             any BRZ_<X> table with input_data\<x>.xlsx is loaded automatically)
  sync_bronze_sources.py     new BRZ_ tables -> dbt sources (models\bronze\_auto_sources.yml, generated)
  run_summary.py             short summary after dbt run / build (rows new / changed / removed)
  test_summary.py            short summary of the dbt test results
  show_results.py            row counts per layer, rejected rows + first rows of the reports
dbt_project\
  dbt_project.yml            settings and variables (Bronze tests only warn)
  profiles.yml               Oracle connection, read from .env
  models\bronze\             Bronze tables as dbt sources + their tests (sources.yml by hand;
                             _auto_sources.yml is generated for new BRZ_ tables)
  models\silver\
    intermediate\            int_*_checked: every bronze row + the rules it breaks (ephemeral, not a table)
    clean\                   SLV_* models (good rows) + their tests
    rejected\                SLV_*_REJECTED models (bad rows) + their tests
  models\gold\               dims\, facts\, reports\ + tests
  macros\                    reusable SQL pieces
  tests\generic\             test definitions used by the yml files
upload_app\                  upload app: backend\ (Python API), frontend\ (web page), start_app.ps1
run_demo.ps1                 the full demo, one command
run_dbt.ps1                  run any dbt command with the .env login
.env                         Oracle login (private, not in git)
```

## Upload app

A small web page to check an Excel file and send it to `input_data\`. One command, one address:

```powershell
.\upload_app\start_app.ps1
```

Open http://localhost:8010. One Python server serves the web page and the API (`/api/...`).

- The first time it builds the web page (`npm run build`, output in `upload_app\frontend\out`).
- After changing the UI code, rebuild with `.\upload_app\start_app.ps1 -Build`.
- On Send, the old `input_data\<source>.xlsx` is moved to `input_data\archive\`.
- A refused file is not saved anywhere; its check result is kept in the Oracle table `UPLOAD_LOG`.
- Everyone logs in with their own user (see **Users and login** below).

Sources come from Oracle, not from code: every `BRZ_*` table in the schema is an upload source
(`BRZ_SALES_ORDERS` -> source `sales_orders`, file `input_data\sales_orders.xlsx`). The expected
columns are the table's columns in table order (without `LOADED_AT`). A new `BRZ_` table shows up
in the app within about a minute; the Data catalog lists it in Bronze as "not yet modelled in dbt".
A new `BRZ_` table is also registered in dbt automatically: it is written as a source into the
generated file `dbt_project\models\bronze\_auto_sources.yml` (do not edit it; the 5 demo tables stay
described by hand in `sources.yml`). This happens when the Rules page is opened and in
`run_demo.ps1` after the load (`scripts\sync_bronze_sources.py`). When the table is dropped it
leaves the file again - unless a rule still reads it: then it stays and a warning is shown.
**Download template** (`GET /api/sources/<source>/template`) gives an empty `.xlsx` with only the
header row of those columns.

What the check looks at (only the file and its columns, not the data quality):

| Result | When |
|---|---|
| **Refused** (cannot send) | not a real `.xlsx` (CSV renamed, old `.xls`, password, damaged), bigger than 25 MB, empty or no data rows, a missing column (also `SKU_ID` or ` sku_id ` instead of `sku_id`: the upload check asks for the exact column names from the database, so every accepted file is guaranteed to load), text in a number column, an unreadable date, text too long or a number too large for its Oracle column. The message gives the row number. |
| **Warning** (send after ticking "I have read the warnings") | extra columns (ignored by the loader), or the columns are in a different order (fine - the loader reads them by name). |
| **Not checked** | blanks, codes like `Yes` instead of `Y`, duplicate rows or IDs, day/month order, the same file sent before. dbt silver repairs these rows or moves them to the `SLV_*_REJECTED` tables with a reason. |

Only for UI development: `npm run dev` in `upload_app\frontend` (http://localhost:3000, live reload);
it talks to the server on port 8010, so keep `start_app.ps1` running next to it.

### Users and login

The demo login (any name and password) is gone. Users live in the Oracle table `APP_USERS`
(made by the app on first start). Passwords are stored only as bcrypt hashes, minimum 8 characters.

| Role | Can do |
|---|---|
| `admin` | everything: check and send files, read the log and the data catalog, manage users |
| `uploader` | check and send files, read the log and the data catalog |
| `viewer` | read the log and the data catalog only |

Create the first admin once (it asks for the password twice and does not show it):

```powershell
cd upload_app
..\.venv\Scripts\python.exe create_user.py --username vishnu --full-name "Vishnu" --role admin
```

After that, the admin adds, changes, disables and resets users in the app. Users are never
deleted - disable them instead, so the upload history keeps their name. Everyone can change
their own password. `create_user.py --list` shows the users; running it again for an existing
user sets a new password and role (useful if the admin password is lost).

### Rules page

**Rules** in the sidebar lists every business rule (one dbt test file per rule in
`dbt_project/tests/business_rules/`) with its layer, table, severity and last result
(PASS / number of bad rows / not run yet). Everyone can read the list and the SQL.

An admin can add a rule without writing SQL: **Add rule** -> choose the table, the column and a
rule type (not empty, unique, between min / max, allowed values, must exist in another table, or
a custom condition) -> **Preview** counts the rows that break the rule right now and shows the
first 10 -> **Save** writes the test file (`R013_<text>_<layer>.sql`). The rule runs with the
next `dbt test` / pipeline run. Rules made on the page can be edited and deleted; every rule can
be switched off (`enabled=false`). The rules that came with the project cannot be deleted.

A new `BRZ_` table can be chosen at once, no YAML to edit: the page registers it as a dbt source
in `models\bronze\_auto_sources.yml` (see **Upload app** above) and the rule reads it with
`{{ source('bronze', '<table>') }}`.

Safety: table and column names can only be picked from the dbt tables, values are written as
escaped SQL values, a custom condition may only use the table's columns, values, operators and a
few functions (no `select`, no `;`, no comments), and the preview only runs a read-only `SELECT`.

## Oracle login

The Oracle host, service, user and password are **only in `.env`**
(`ORACLE_HOST`, `ORACLE_PORT`, `ORACLE_SERVICE`, `ORACLE_USER`, `ORACLE_PASSWORD`).
`.env` is not in git. The scripts and `profiles.yml` read it; the password is never printed.

## Notes

- Versions: dbt-core 1.12.7, dbt-oracle 1.12.0, Python 3.12. No Oracle client install is needed (thin mode).
- Every dbt model is a **table**, not a view: the Oracle user has no `CREATE VIEW` right.
- `dbt docs generate` runs **before** `dbt test`, because it overwrites `target\run_results.json`.
  The test summary reads that file.
