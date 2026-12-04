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

## Notes

* Memory: the stack is kept small (1 web worker, at most 4 tasks at once).
* The tasks use their own Python in `/opt/cg-venv` (dbt 1.12.7 + dbt-oracle 1.12.0, pandas, openpyxl, oracledb).
* The tasks can run `docker exec` / `docker cp` into `openmetadata_ingestion` (the Docker socket is shared with the containers).
* Both DAGs run only when you trigger them (no schedule).
* A warning like `The "..." variable is not set` when you run `docker compose` is harmless: one value
  in `.env` has a `$` sign. The containers get the value unchanged (`format: raw` in docker-compose.yml).
