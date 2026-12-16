# dbt results in OpenMetadata

After every dbt run, the tables, the lineage and the **dbt test results** of this
project are sent to OpenMetadata (service name: `oracle_consumer_goods`).

## 1. Start OpenMetadata (once, before the demo)

Docker Desktop must be running. Then:

```powershell
cd D:\vishnu\openmetadata
docker compose up -d
```

Wait a few minutes until http://localhost:8591 opens in the browser.

To stop it again (frees memory): `docker compose stop` in the same folder.

## 2. Send the dbt results - one command

```powershell
.\openmetadata\push_to_openmetadata.ps1
```

`run_demo.ps1` runs this by itself as its last step (step 8), so normally you do nothing.
Leave it out with `.\run_demo.ps1 -NoOpenMetadata`.

`.\run_dbt.ps1 test` (and `.\run_dbt.ps1 build`) also runs it by itself when dbt is finished
(switch it off with `$env:DBT_NO_OPENMETADATA = "1"`). With `--select` only the selected tests get a new result.
A plain `dbt test` does not send anything: run the command above afterwards.

What it does:

| Part | What happens |
|---|---|
| 1 | Checks that all project tables are in OpenMetadata. If one is missing (first run, or a new dbt model), it reads the table list and columns from Oracle |
| 2 | **Fast way** (normal): sends only the test results of `run_results.json` (`push_results_fast.py`). **Full way** (`-Full`, or by itself when the fast way is not possible): copies `manifest.json`, `catalog.json`, `run_results.json` from `dbt_project\target` and sends models, descriptions, lineage, tests and test results |
| 3 | Prints the business rules (R001, R002, ...) with table and status, as OpenMetadata now shows them |

- If OpenMetadata or Docker is not running, it prints `OpenMetadata is not running - skipped` and ends without an error.
- After a column was added or changed in Oracle, run it once with `-Refresh`:
  `.\openmetadata\push_to_openmetadata.ps1 -Refresh`
- After a change in the dbt models, descriptions or lineage, run it once with `-Full`:
  `.\openmetadata\push_to_openmetadata.ps1 -Full`
- A new, deleted or renamed dbt test, or a new table, is noticed: then the full way is done by itself
  (it prints `The fast way is not possible this time - doing the full push instead.`).
- Run `dbt test` last before pushing (`run_demo.ps1` does this): `dbt docs generate` overwrites the test results file.
- Part 2 takes about 1.5 minutes the fast way and about 3-4 minutes the full way.
  The very first run (or a run with many new tests) is slower, about 8 minutes.

## 3. Where to look in OpenMetadata

Open http://localhost:8591 and sign in.

- **Tables**: Explore -> Databases -> `oracle_consumer_goods` -> `ORCL` -> `vishnu_aroha26`
- **Test results of one table**: open the table (for example `SLV_SALES_ORDERS`) -> tab **Data Observability** -> **Data Quality** (in older versions the tab is called *Profiler & Data Quality* / *Tests*)
- **All tests on one page**: left menu **Observability -> Data Quality** -> tab *Test Cases*; type `R0` in the search box to see only the business rules
- **Lineage**: open a table (for example `RPT_MONTHLY_SALES`) -> tab **Lineage**
- **dbt SQL of a model**: open a table -> tab **dbt**

Good to know:

- A dbt **warning** (the Bronze tests only warn) is shown as **Failed** in OpenMetadata. It has no "warning" status.
- Only this project's tables are included (`BRZ_*`, `SLV_*`, `DIM_*`, `FCT_*`, `RPT_*` of this dbt project).
  The list comes from dbt's `manifest.json`, so a new model is added automatically.
- The older service `oracle_mfg` (old manufacturing demo) is not touched.
- A dbt test that was deleted or renamed is removed from OpenMetadata by the push (`remove_old_tests.py`).
  Only test cases that came from dbt are removed; test cases added in OpenMetadata itself are kept
  (the supported types become dbt rules, see part 4).
- A test written as a single SQL file (`dbt_project\tests\business_rules\*.sql`) is attached to the
  **first** table dbt lists for it (the first `ref()` / `source()` in the SQL).
  So name the table that is being checked first, the lookup table after it.
- `NO RESULT` in the rule table means the test is new and `dbt test` has not run since: run the demo again.

## 4. Add a business rule in OpenMetadata

A rule can be added in OpenMetadata only; it becomes a dbt rule by itself.

1. Open the table (for example `SLV_SALES_ORDERS`) -> tab **Data Observability** -> **Add** -> **Test Case**.
2. Choose one of the test types below, fill it in, write the rule text in **Description**, and save.
3. Run `.\run_dbt.ps1 test` (or `.\run_demo.ps1`).

| Test type in OpenMetadata | Level | Fill in | dbt rule |
|---|---|---|---|
| Column Values To Be Not Null | Column | the column | no empty value |
| Column Values To Be Unique | Column | the column | no value twice |
| Column Values To Be Between | Column | the column, **Min** and / or **Max** (number; a date as `YYYY-MM-DD`) | value between min and max |
| Column Values To Be In Set | Column | the column, **Allowed Values** | every value must be in the list |
| Custom SQL Query | Table | **SQL Expression**; leave Strategy on `ROWS` and Threshold empty or `0` | your query |

The other built-in test types (row count, column count, max / min / mean, regex, ...) work too:
see the table **Test types the pipeline runs** in `DOCKER_SETUP.md`, section 9.

**Custom SQL Query:** write one `SELECT` that returns the **bad rows** (0 rows = pass), for example

```sql
select order_id, line_no, qty from SLV_SALES_ORDERS where qty > 1000
```

No semicolon, no comments, only `SELECT`. Use the plain table names of this project (`SLV_...`, `BRZ_...`,
`DIM_...`; `vishnu_aroha26.SLV_...` also works); the query must read the table the test was added on.
With more than one table give each a short name: `from SLV_SALES_ORDERS o join SLV_PRODUCTS p on ...`.

What happens before dbt tests run (`sync_rules_from_openmetadata.py`, called by `run_dbt.ps1 test` / `build`
and by `run_demo.ps1`):

- The test case becomes a file in `dbt_project\tests\business_rules\` with the next free rule id (`R014_...`),
  `created_by: openmetadata`. Bronze table = warning only, Silver / Gold table = must pass.
  It is listed on the Rules page of the upload app like every other rule.
- The **original test case is deleted** in OpenMetadata. After the push at the end of the same run the
  dbt rule (`R014_...`) is shown on the table instead, with dbt's result. The push is the full way this one time.
- Another test type, or a SQL query that is not accepted, is **left as it is** in OpenMetadata and one line says why.
- Nothing is done when OpenMetadata is not running, or with `$env:DBT_NO_OPENMETADATA = "1"` / `.\run_demo.ps1 -NoOpenMetadata`.

## Files

```
oracle_metadata.yml        what to read from Oracle (tables, columns)
dbt_metadata.yml           which dbt files to send
run_ingestion.ps1          runs one of the two .yml files inside the OpenMetadata container
push_to_openmetadata.ps1   the one command (parts 1-3 above)
om_tools.py                read-only helper: table list, rule results, check
push_results_fast.py       fast way: sends only the test results (called by the push)
push_failed_rows.py        sends the failed records (first 50) of every failed test (called by the push)
remove_old_tests.py        removes test cases of dbt tests that no longer exist (called by the push)
sync_rules_from_openmetadata.py   rules added in the OpenMetadata UI -> dbt rule files (called before dbt test)
```

Check what is in OpenMetadata (counts of tables, lineage, tests):

```powershell
.venv\Scripts\python.exe openmetadata\om_tools.py check
```

Passwords are not stored here: the Oracle login comes from `.env` in the project folder,
the OpenMetadata token from `D:\vishnu\openmetadata\.env`.
