# Airflow 3.3.2 (Python 3.12) image for the consumer goods pipeline.
# Build:  docker compose build      (the build context holds only the docker/ folder, see .dockerignore)

# Only used to copy the docker CLI program (client only, no Docker engine).
FROM docker:29-cli AS dockercli

FROM apache/airflow:3.3.2-python3.12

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
