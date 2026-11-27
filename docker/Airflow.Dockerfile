FROM apache/airflow:3.1.8-python3.12@sha256:740da888bf8367e75e6db8c8cd62c4d7b4e6744cdf0e9b53bf4467458f8dadab
COPY --chown=airflow:root requirements.lock /home/airflow/requirements.lock
# Isolate application pins from Airflow's own vetted dependency set.
RUN python -m venv /home/airflow/jobradar-venv \
    && /home/airflow/jobradar-venv/bin/pip install --no-cache-dir -r /home/airflow/requirements.lock
COPY --chown=airflow:root jobradar /home/airflow/jobradar
COPY --chown=airflow:root dags /home/airflow/jobradar-dags
ENV AIRFLOW__CORE__DAGS_FOLDER=/home/airflow/jobradar-dags
