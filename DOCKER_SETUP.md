# Run the Airflow pipeline in Docker

Airflow 3.3.2 runs in Docker Desktop (Windows). Open Airflow at **http://localhost:8095**, user **admin**.

What runs (compose project `cg_airflow`):

| Container | Job |
|---|---|
| cg_airflow_postgres | Airflow's own tables (not your Oracle data) |
| cg_airflow_init | first-time setup, then it stops (that is normal) |
| cg_airflow_apiserver | web page + REST API (port 8095) |
| cg_airflow_scheduler | starts the tasks |
| cg_airflow_dag_processor | reads the DAG file |
| cg_airflow_triggerer | waits for deferred tasks |
| cg_upload_app | the upload app: web page + API (port 8096), see section 8 |

The Airflow containers also join the network `openmetadata_app_net`, so they can reach OpenMetadata.

## 1. Before the first start

1. Start Docker Desktop.
2. Start OpenMetadata first (its own compose in `D:\vishnu\openmetadata`). It makes the network `openmetadata_app_net`.
3. Check that the project's `.env` file is filled in (Oracle, SMTP, Power BI keys).
4. The pipeline needs OpenMetadata's token: see section 7 (`get_token.py`).

## 2. Start

Open PowerShell in the project folder:

```powershell
cd D:\vishnu\dbt-consumer-goods-docker
docker compose up -d --build
```

The first time it builds the image (a few minutes). Wait about 1-2 minutes, then check:

```powershell
docker compose ps
```

All services should say `healthy` (cg_airflow_init says `Exited (0)` - that is fine).

## 3. Stop

```powershell
docker compose down
```

Your data stays (Postgres and the password file are in Docker volumes).
`docker compose down -v` deletes them too: then Airflow starts fresh with a NEW admin password.

## 4. See the admin password

The password is made at the first start and kept in a file inside Docker:

```powershell
docker exec cg_airflow_apiserver cat /opt/airflow/shared/simple_auth_manager_passwords.json.generated
```

It shows `{"admin": "..."}`. Log in with user `admin` and that password.

## 5. Logs

* Task logs: `D:\vishnu\dbt-consumer-goods-docker\logs\airflow\` (also in the Airflow web page).
* Container logs: `docker compose logs -f airflow-scheduler` (or `airflow-apiserver`, `airflow-dag-processor`, `airflow-init`).

## 6. After changing things

* Changed the DAG or a script: nothing to do, the folder is shared live with the containers.
* Changed `.env`: `docker compose up -d` (it restarts the containers with the new values).
* Changed `Dockerfile` or `docker/`: `docker compose up -d --build`.

## 7. Set up on the office PC (from GitHub)

1. Install **Docker Desktop** (WSL 2 mode) and **Git**, then start Docker Desktop.
2. Make one parent folder, for example `D:\vishnu`.
3. Copy the folder `openmetadata` from the old PC into it (USB or network share).
   It holds the OpenMetadata compose file and all the tool data (rules, test cases, lineage).
4. Get the code from GitHub, next to it:
   ```powershell
   cd D:\vishnu
   git clone https://github.com/vishnu44-sketch/dbt-consumer-goods.git dbt-consumer-goods-docker
   ```
   Now you have `D:\vishnu\openmetadata` and `D:\vishnu\dbt-consumer-goods-docker` side by side.
5. In `dbt-consumer-goods-docker`: copy `.env.example` to `.env` and fill in the values
   (Oracle, SMTP, Power BI). `.env` is never on GitHub.
6. Start OpenMetadata first and wait until it is healthy (about 3-5 minutes):
   ```powershell
   cd D:\vishnu\openmetadata
   docker compose up -d
   ```
   Open http://localhost:8591 to check.
7. Start Airflow (the first time builds the image, about 10 minutes):
   ```powershell
   cd D:\vishnu\dbt-consumer-goods-docker
   docker compose up -d --build
   docker compose ps
   ```
8. Read the admin password (section 4), open http://localhost:8095, log in as `admin`.
9. Click **Consumer Goods Pipeline** -> **Trigger**. All boxes should turn green.

If the office PC cannot reach Oracle, the box "Check the Oracle connection" turns red: ask IT to open port 1521 to the AWS server.

## 8. Upload app

The upload app (check an Excel file, then send it to the pipeline) runs in the container
`cg_upload_app`. Open **http://localhost:8096** and log in.

* It starts together with the rest (`docker compose up -d`). Only the app: `docker compose up -d upload-app`.
* The web page is built inside Docker. You do not need Node.js on the PC.
* Users and the upload log are in Oracle (tables `APP_USERS` and `UPLOAD_LOG`), same login as the pipeline (`.env`).
* A sent file is saved as `input_data\<source>.xlsx` (the old file moves to `input_datarchive\`).
  The pipeline reads it on its next run. The app does not start the pipeline: trigger it in Airflow (http://localhost:8095).
* The app's login secret is made at the first start and kept inside Docker
  (`/opt/airflow/shared/upload_app_secret.env`). It is never in Git.

### Create a user

The same command works in PowerShell and in Git Bash. It asks for the password two times (you do not see what you type):

```powershell
docker exec -it cg_upload_app create-user --username vishnu --full-name "Vishnu" --role admin
```

Roles: `admin` (everything + manage users), `uploader` (check + send files), `viewer` (read only).
List the users:

```powershell
docker exec cg_upload_app create-user --list
```

If Git Bash says `the input device is not a TTY`, put `winpty` in front: `winpty docker exec -it cg_upload_app create-user ...`

### After changing things

* Changed the backend (`upload_appackend`, Python): `docker compose restart upload-app`
* Changed the web page (`upload_approntend`) or the `Dockerfile`: `docker compose up -d --build upload-app`
* Logs: `docker compose logs -f upload-app`

## 9. Add a new rule in the tool

You can make a NEW kind of rule in OpenMetadata. No code change is needed.
You write the SQL once in the Test Library. Then you use it on any table.

### Step 1 - make the rule type (one time)

1. Open http://localhost:8591/test-library (menu **Test Library**).
2. Click **Add Test Definition** and fill in:
   * **Name**: a short name without spaces, for example `valueNotAboveMax`.
   * **Display Name**: what people see, for example `Value not above max`.
   * **SQL Query**: one SELECT that returns the BAD rows (0 rows = pass). See the example below.
   * **Entity Type**: `COLUMN` (rule for one column) or `TABLE` (rule for the whole table).
   * **Test Platforms**: keep `OpenMetadata`.
   * **Supported Data Types**: the column types the rule is for.
     Numbers: `NUMBER`. Text: `VARCHAR` and `CHAR`. Dates: `DATE` and `TIMESTAMP`. (For `TABLE` pick any one.)
   * **Parameters**: click **Add Parameter** for every value the user must type.
     Give it a **Name** without spaces (for example `maxValue`) and a **Display Name**.
3. Click **Save**.

Words you can use in the SQL Query (the tool fills them in):

| Write | It becomes |
|---|---|
| `{{ table_name }}` | the table the test is added on |
| `{{ column_name }}` | the column the test is added on |
| `{{ maxValue }}` | the value typed for the parameter `maxValue` |

Example:

```sql
select t.*
from {{ table_name }} t
where t.{{ column_name }} > {{ maxValue }}
```

Rules for the SQL:

* Only one SELECT. No `;`, no comments, no INSERT / UPDATE / DELETE.
* It must read `{{ table_name }}`. Give the table a short name (`t`) and use it for the columns.
* It may also read other tables of this project by name (for example `join DIM_PRODUCT p on ...`).
* A text value goes in quotes: `'{{ status }}'`. A number goes without quotes.
* On SILVER / GOLD tables add `and t.is_deleted = 'N'` to check only the current rows.

### Step 2 - use it on a table

1. Open the table (for example `FCT_SALES`) -> **Data Observability** -> **Add Test Case**.
2. Pick the column (for example `qty`) and the **Test Type** `Value not above max`.
3. Type the value (**Max value** = `1000`), give a name and a description, and save.
4. Trigger the pipeline in Airflow. The rule becomes a file in `dbt_project\tests\business_rules\` and dbt runs it.
   On a BRONZE table it only warns. On a SILVER / GOLD table it is an error.

The rule keeps the category (**Data Quality Dimension**, for example `Validity`) of its Test Type.
So the page **Data Quality** counts it in the right box of **Data Dimensions**, not under `No Dimension`.
The box is right after the run that sent the rule's result: the box **Send test results to OpenMetadata**
checks the counts at every run and corrects a rule that is counted wrong (one line in its log).

Where the result shows:

* A rule on **one column** (for example `qty`) belongs to that column. The lineage shows its
  passed / aborted / failed count on the column `qty` of the table box, and in the count of the table.
* A rule on the whole table, on two columns, or one that reads a second table belongs to the table.
  It shows only in the count of the table box.
* A rule from an earlier run that still belongs to the table is moved to its column at the next run.
  The log of the box **Rules added in OpenMetadata -> dbt** has one line per moved rule. Its results of
  before the move are not kept. Switched off, its display name and its category stay as they were.

If the SQL is missing or not allowed, the run goes on. The log of the box
**Rules added in OpenMetadata -> dbt** says why in one line, and the test case stays in OpenMetadata.

### Switch it off / on

* One rule: Test Library -> find the row with the name of the rule (for example
  `R002_is_active_..._silver`, Test Platforms `dbt, OpenMetadata`) -> switch it off.
  (The row of a rule on the whole table has `_table` at the end of its name.)
  On again = it runs again. (The switch can be used after the first run that sent the rule's result.)
* All rules of this type: Test Library -> switch the definition off (on again = they run again).
* Also possible for one rule: put the word `DISABLE` at the start of the description of its test case.

It works from the next pipeline run. A switched-off rule then shows the status **Aborted** on its
test case, with the text `SWITCHED OFF in OpenMetadata (...)`. dbt does not run it.

To delete one rule: delete its row in the Test Library (bin icon). The next run removes the rule file.

### See the failed records

When a rule fails, the tool shows the records too, not only the count:

1. Open the table -> **Data Observability** -> click the failed test case.
2. The failed rows are in the table under its result.

Good to know:

* Only the first **50** failed rows are shown (to change it: the variable `OM_FAILED_ROWS`). Long text is cut after 500 characters.
* It works for BRONZE, SILVER and GOLD rules. The box **Send test results to OpenMetadata** sends the rows;
  its log has one line per rule, for example `R003: 12 failed row(s) sent to OpenMetadata`.
* A rule on one value of a table (row count, column count, sum, ...) shows one row with that value, not records.
* When the rule passes at a later run, its old rows are gone.
* The old rows of a rule that is **switched off** stay until it runs again: the ingestion-bot of the tool
  has no right to remove them (the log says so in one line).

### Test types the pipeline runs

You can also pick a built-in **Test Type** of the tool in **Add Test Case**. No Step 1 is needed.
At the next pipeline run it becomes a dbt rule, like above. Min and Max are both included; one of the two may stay empty.

| Test Type in the tool | On | Passes when |
|---|---|---|
| Table Row Count To Equal | table | the number of rows is exactly **Count** |
| Table Row Count To Be Between | table | the number of rows is between **Min** and **Max** |
| Table Row Inserted Count To be Between | table | the number of rows of the last N hours / days / months / years is between **Min Row Count** and **Max Row Count**. **Column Name** = a date column, **Range Type** = `HOUR`, `DAY`, `MONTH` or `YEAR`, **Interval** = N |
| Table Column Count To Equal | table | the table has exactly **Count** columns |
| Table Column Count To Be Between | table | the number of columns is between **Min** and **Max** |
| Table Column Name To Exist | table | the table has the column **Column Name** |
| Table Column Names To Match Set | table | the table has exactly the columns of **Column Names** (comma separated). **Ordered** on = also in this order |
| Column Value Max. / Min. / Mean / Median / Std Dev To Be Between | number column | the highest / lowest / average / middle value / standard deviation is between **Min** and **Max** |
| Column Values Sum To Be Between | number column | the sum is between **Min** and **Max** |
| Column Value Lengths To Be Between | text column | every text has between **Min** and **Max** characters |
| Column Values Missing Count | column | the number of empty values is exactly **Missing Count**. **Missing Value to Match** (for example `["NA","N/A"]`) = these values count as empty too |
| Column Values To Be Not In Set | column | no value is one of **Forbidden Values** |
| Column Values To Match Regex Pattern | text column | every value matches the **RegEx Pattern** (empty values are not checked) |
| Column Values To Not Match Regex | text column | no value matches the **RegEx Pattern** (an empty value fails, like in OpenMetadata) |
| Column Values To Be Not Null / Unique / Between / In Set | column | as before |
| Custom SQL Query | table | your SELECT returns no rows |

On SILVER / GOLD tables only the current rows (`is_deleted = 'N'`) are counted. A wrong value (for example a
text in **Min**) does not stop the run: the log says why in one line and the test case stays in OpenMetadata.

Not run by the pipeline (they stay in the tool, the log says why):

| Test Type in the tool | Why |
|---|---|
| Compare 2 tables for differences | it uses OpenMetadata's own diff engine, not one SELECT. Write the comparison as a **Custom SQL Query** |
| Column Values To Be At Expected Location | it needs OpenMetadata's own map data (cities / postal codes), which is not in Oracle |

## 10. Bronze / Silver / Gold rules and test cases

### The Bronze / Silver / Gold rules in the Test Library (add test cases by hand)

One command puts 17 rules in the Test Library (Bronze 6, Silver 6, Gold 5). It adds **no test case**.
Their names start with the layer, for example `Bronze - Completeness - Non-Empty Batch`,
`Silver - Consistency - Referential Integrity`, `Gold - Uniqueness - Reporting Grain`.
Run in Git Bash (the containers must be running):

```bash
MSYS_NO_PATHCONV=1 docker exec cg_airflow_scheduler /opt/cg-venv/bin/python /opt/project/openmetadata/add_layer_test_cases.py --library
```

Look at them: http://localhost:8591/test-library.
The description of each rule says what it checks, on which table to add it and what to type.

Add a test case by hand - example `Silver - Consistency - Referential Integrity`:

1. Open the table `SLV_SALES_ORDERS` -> **Data Observability** -> **Add Test Case**.
2. Choose **Column Level** and the column `sku_id`.
3. **Test Type**: `Silver - Consistency - Referential Integrity`.
4. **Master table** = `SLV_PRODUCTS`, **Master column** = `sku_id`.
5. Give a name (for example `slv_sales_orders_sku_in_products`) and a description, and save.
6. Trigger the pipeline in Airflow. The test case becomes a dbt rule (`R001_...`) and gets its result.

What to pick and type for each of our 19 test cases: the two **Add by hand** columns of
`docs\data_quality_test_cases.xlsx`.

Good to know:

* A rule for a whole table (no column) is under **Table Level**; a rule on a column is offered only for
  columns of the right kind (text / number).
* 3 Gold rules are made for one table: `Silver-to-Gold Reconciliation` (only `FCT_SALES`),
  `Cross-Mart Alignment` (only `RPT_TOP_PRODUCTS`), `No Missing Regions` (only `RPT_MONTHLY_SALES`).
  `Enrichment Fill Rate` and `Reporting Grain` are only for tables with the column `is_deleted` (not `BRZ_`).
* A wrong table or a wrong value does not stop the run: the log of the box
  **Rules added in OpenMetadata -> dbt** says why in one line, and the test case stays in the tool.
* Switch a rule off / on in the Test Library: the same as in section 9.
* Run the command again after a change in `openmetadata\layer_test_cases.py`: the rules are updated, nothing is added twice.

Take the 17 rules out of the Test Library again (a rule that is still used by a test case or a dbt rule
is not removed; the command says which):

```bash
MSYS_NO_PATHCONV=1 docker exec cg_airflow_scheduler /opt/cg-venv/bin/python /opt/project/openmetadata/add_layer_test_cases.py --remove-library
```

### Add the test cases in one go (not by hand)

The list of data quality test cases (17, by layer) is in one file:
`openmetadata\layer_test_cases.py`. It has 19 test cases on our tables (bronze 8, silver 6, gold 5), each with its category,
table, column, test type and values. One command adds them to the tool, so you do not click
**Add Test Case** 19 times. The same file makes the Excel file.

Run these in Git Bash (the containers must be running):

See the list (nothing is changed):

```bash
MSYS_NO_PATHCONV=1 docker exec cg_airflow_scheduler /opt/cg-venv/bin/python /opt/project/openmetadata/add_layer_test_cases.py --list
```

Add the test cases to the tool:

```bash
MSYS_NO_PATHCONV=1 docker exec cg_airflow_scheduler /opt/cg-venv/bin/python /opt/project/openmetadata/add_layer_test_cases.py
```

Then **trigger the pipeline** in Airflow (http://localhost:8095). Each test case becomes a dbt rule
(`R001_...`, `R002_...`), dbt runs it and the result shows in the tool.

Make the Excel file `docs\data_quality_test_cases.xlsx` again (after a change in the list):

```bash
MSYS_NO_PATHCONV=1 docker exec cg_airflow_scheduler /opt/cg-venv/bin/python /opt/project/openmetadata/add_layer_test_cases.py --excel
```

Good to know:

* You can run the command again. Nothing is added twice, also after the pipeline made the rules.
* 3 BRONZE test cases fail on the demo data (bad rows are in the demo files on purpose). A failed
  BRONZE rule holds back the tables built from that BRZ_ table. So they are **not added**; the command
  prints them with the reason. To add them too, put `--include-failing-bronze` at the end.
* A failed SILVER / GOLD rule does not hold back anything: the box **dbt test: all rules** turns red.
  On the demo data 1 does that (`slv_distributors_email_fill_rate`: 3 of 100 distributors have no e-mail).
* Only one layer: add `--layer bronze` (or `silver`, `gold`). Only some: `--only <name> <name>`.
  Only look, add nothing: `--dry-run`.
* A table or test type that is missing in the tool is reported in one line and left out; the rest is added.
* Not applicable to our data (no rule): UoM and currency normalization, dashboard refresh readiness.
  The Excel file says why, and which test cases are only partly covered.

## 11. Test only the SILVER or the GOLD rules (no load)

Two small jobs in Airflow (http://localhost:8095). They run only when you trigger them:

| Job | What it tests |
|---|---|
| **Consumer Goods: test SILVER rules** (`consumer_goods_test_silver`) | only the SILVER rules |
| **Consumer Goods: test GOLD rules** (`consumer_goods_test_gold`) | only the GOLD rules |

Each job has 3 boxes:

1. **Read the rules from OpenMetadata** - new rules and switched-off rules, like the main pipeline.
2. **dbt test: SILVER (or GOLD) rules only** - red = a rule failed.
3. **Send results and failed records to OpenMetadata** - runs also when box 2 is red.

They do **not** load the Excel files and do **not** build or change any table. The tables are tested
as they are in Oracle now. The rules of the other layers keep their last result in the tool.

To trigger: Airflow -> **Dags** -> the job -> **Trigger**.

Example - see a GOLD rule fail (the rule "gross = qty x price" is on `FCT_SALES`):

1. In Oracle change one value by hand and commit:

   ```sql
   update fct_sales set gross_amount = gross_amount + 1 where order_id = 'SO000001' and line_no = 1;
   commit;
   ```

2. Trigger **Consumer Goods: test GOLD rules**.
3. In the tool the rule shows **Failed**, with the changed row under its result.

Good to know:

* The next run of the main pipeline puts the value of the Excel file back (it loads the tables again).
  The rule then passes again.
* A rule belongs to the layer of its table (the end of its name: `..._silver`, `..._gold`).
* A switched-off rule is not run and shows **Aborted**, like in the main pipeline.
* Only one dbt step runs at a time. Each job sends its own results, also when both are triggered together.
  Trigger them when the main pipeline is not running.

## Notes

* Memory: the stack is kept small (1 web worker, at most 4 tasks at once).
* The tasks use their own Python in `/opt/cg-venv` (dbt 1.12.7 + dbt-oracle 1.12.0, pandas, openpyxl, oracledb).
* The tasks can run `docker exec` / `docker cp` into `openmetadata_ingestion` (the Docker socket is shared with the containers).
* All DAGs run only when you trigger them (no schedule).
* A warning like `The "..." variable is not set` when you run `docker compose` is harmless: one value
  in `.env` has a `$` sign. The containers get the value unchanged (`format: raw` in docker-compose.yml).
