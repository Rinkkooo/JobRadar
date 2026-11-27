"""Airflow owns schedules and retries; the shared CLI owns transaction boundaries."""

import json
import os
import subprocess
from datetime import UTC, datetime, timedelta

from airflow.exceptions import AirflowException
from airflow.sdk import dag, task

PYTHON = "/home/airflow/jobradar-venv/bin/python"


def pipeline_command(*args):
    proc = subprocess.run(
        [PYTHON, "-m", "jobradar.cli", *args],
        cwd="/home/airflow",
        capture_output=True,
        text=True,
        timeout=1500,
        check=False,
    )
    print(proc.stderr, end="")
    if proc.returncode:
        raise AirflowException("JobRadar command failed. Review the ingestion run log.")
    result = json.loads(proc.stdout)
    print(result)
    return result


def source_dag(source, schedule):
    @dag(
        dag_id=f"jobradar_{source}",
        schedule=schedule,
        start_date=datetime(2025, 1, 1, tzinfo=UTC),
        catchup=False,
        max_active_runs=1,
        tags=["jobradar", source],
        default_args={
            "retry_delay": timedelta(minutes=5),
            "retries": 1,
            "execution_timeout": timedelta(minutes=30),
        },
    )
    def jobradar_source():
        @task
        def extract_transform_validate_load():
            if source == "local":
                from airflow.sdk import get_current_context

                run = get_current_context()["dag_run"]
                filename = (run.conf or {}).get("file", "")
                if (
                    not filename
                    or "/" in filename
                    or "\\" in filename
                    or not filename.endswith((".json", ".csv"))
                ):
                    raise AirflowException(
                        "Pass a CSV or JSON filename from the mounted imports directory."
                    )
                return pipeline_command("ingest", "local", "--path", f"/imports/{filename}")
            result = pipeline_command("ingest", source)
            if result.get("previous_status") in {"failed", "interrupted", "running"}:
                raise AirflowException(
                    "The last source attempt failed and its cooldown is still in effect."
                )
            return result

        @task
        def refresh_warehouse(result):
            if result["status"] != "skipped":
                pipeline_command("sync")

        @task
        def evaluate_profile():
            pipeline_command("match")

        @task(trigger_rule="all_done")
        def send_notifications():
            pipeline_command("notify")

        @task(trigger_rule="one_failed", retries=0)
        def report_failure():
            # An all-done notification leaf can otherwise mask a failed upstream task.
            raise AirflowException("JobRadar pipeline task failed")

        load = extract_transform_validate_load()
        warehouse = refresh_warehouse(load)
        matching = evaluate_profile()
        notification = send_notifications()
        [load, warehouse] >> matching
        matching >> notification
        [load, warehouse, matching, notification] >> report_failure()

    return jobradar_source()


if os.getenv("DEMO_ENABLED", "true") == "true":
    demo = source_dag("demo", "@hourly")
local = source_dag("local", None)
if os.getenv("REMOTIVE_ENABLED") == "true":
    remotive = source_dag("remotive", "0 */12 * * *")
if os.getenv("HH_POLICY_APPROVED") == "true":
    hh = source_dag("hh", "15 */4 * * *")
