# Airflow 3.3.2 (Python 3.12) image for the consumer goods pipeline.
# Build:  docker compose build      (the build context holds only the docker/ folder and the
#         upload app web page code, see .dockerignore)
# Two build targets: "airflow" (the Airflow services) and "upload-app" (the upload app, at the end).

# Only used to copy the docker CLI program (client only, no Docker engine).
FROM docker:29-cli AS dockercli

FROM apache/airflow:3.3.2-python3.12 AS airflow

USER root

# docker CLI: the tasks run "docker exec / docker cp openmetadata_ingestion ..."
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker

# The project's Python packages in their OWN venv, apart from Airflow's packages (no version clash).
#   /opt/cg-venv/bin/python  and  /opt/cg-venv/bin/dbt
ENV PIP_USER=false
RUN python -m venv /opt/cg-venv \
 && /opt/cg-venv/bin/pip install --no-cache-dir --upgrade pip \
 && /opt/cg-venv/bin/pip install --no-cache-dir \
      dbt-core==1.12.7 \
      dbt-oracle==1.12.0 \
      oracledb==26.2.0 \
      pandas==3.1.1 \
      openpyxl==3.1.5 \
      python-dotenv==1.2.4 \
 && /opt/cg-venv/bin/dbt --version
# The rules sync imports the upload app's rule code, which needs these.
RUN /opt/cg-venv/bin/pip install --no-cache-dir fastapi==0.165.0 python-multipart==0.0.34 PyJWT==2.15.1 bcrypt==5.0.0

# Helper scripts (start wrapper + first-time setup). sed removes Windows line ends, if any.
COPY docker/cg-entrypoint.sh docker/airflow-init.sh /opt/cg-docker/
RUN sed -i 's/\r$//' /opt/cg-docker/*.sh \
 && chmod 755 /opt/cg-docker/*.sh \
 && mkdir -p /opt/airflow/shared \
 && chown 50000:0 /opt/airflow/shared \
 && chmod 770 /opt/airflow/shared

USER airflow

# Same as the Airflow image, plus: load the generated secrets file before Airflow starts.
ENTRYPOINT ["/usr/bin/dumb-init", "--", "/opt/cg-docker/cg-entrypoint.sh"]
CMD []


# ---------------------------------------------------------------------------------------------
# Upload app (service "upload-app" in docker-compose.yml). Everything above this line is the
# Airflow image (build target "airflow") and stays as it was.
# ---------------------------------------------------------------------------------------------

# Builds the web page (Next.js static export) - so no Node.js is needed on the PC.
FROM node:22-bookworm-slim AS uibuild
WORKDIR /ui
ENV NEXT_TELEMETRY_DISABLED=1
COPY upload_app/frontend/package.json upload_app/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY upload_app/frontend/ ./
RUN npm run build && test -f out/index.html

# The Airflow image + a web server for the backend + the built web page.
FROM airflow AS upload-app
USER root
RUN /opt/cg-venv/bin/pip install --no-cache-dir uvicorn==0.54.0
COPY --from=uibuild /ui/out /opt/upload-ui
COPY docker/upload-app.sh /opt/cg-docker/upload-app.sh
COPY docker/create-user.sh /usr/local/bin/create-user
RUN sed -i 's/\r$//' /opt/cg-docker/upload-app.sh /usr/local/bin/create-user \
 && chmod 755 /opt/cg-docker/upload-app.sh /usr/local/bin/create-user
USER airflow
WORKDIR /opt/project/upload_app
ENTRYPOINT ["/usr/bin/dumb-init", "--", "/opt/cg-docker/upload-app.sh"]
CMD []
