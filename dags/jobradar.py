"""Airflow owns schedules and retries; the shared CLI owns transaction boundaries."""

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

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
                    not isinstance(filename, str)
                    or not filename
                    or "/" in filename
                    or "\\" in filename
                    or not filename.endswith((".json", ".csv"))
                ):
                    raise AirflowException(
                        "Pass a CSV or JSON filename from the mounted imports directory."
                    )
                target = (Path("/imports") / filename).resolve()
                if target.parent != Path("/imports").resolve():
                    raise AirflowException("The import must resolve inside the imports directory.")
                return pipeline_command("ingest", "local", "--path", str(target))
            result = pipeline_command("ingest", source)
            return result

        @task
        def refresh_warehouse(result):
            if result["status"] != "skipped":
                pipeline_command("sync")

        @task
        def evaluate_profile(result):
            if result["status"] != "skipped":
                pipeline_command("match", "--dataset", "demo" if source == "demo" else "real")

        @task(retries=0)
        def report_partial(result):
            if result["status"] == "partial":
                raise AirflowException(
                    "Partial source load. The validated prefix has been published."
                )

        @task(trigger_rule="all_done")
        def send_notifications():
            pipeline_command("notify")

        @task(trigger_rule="one_failed", retries=0)
        def report_failure():
            # An all-done notification leaf can otherwise mask a failed upstream task.
            raise AirflowException("JobRadar pipeline task failed")

        load = extract_transform_validate_load()
        warehouse = refresh_warehouse(load)
        matching = evaluate_profile(load)
        notification = send_notifications()
        partial = report_partial(load)
        warehouse >> matching
        matching >> notification
        [warehouse, matching, notification] >> partial
        [load, warehouse, matching, notification, partial] >> report_failure()

    return jobradar_source()


# The database gate controls HTTP traffic. Stagger ticks so an enabled source
# can recover from a delayed run without shortening its provider cooldown.
demo = source_dag("demo", "@hourly")
local = source_dag("local", None)
remotive = source_dag("remotive", "5,35 * * * *")
arbeitnow = source_dag("arbeitnow", "15,45 * * * *")
hh = source_dag("hh", "25,55 * * * *")
