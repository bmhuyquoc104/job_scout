from datetime import timedelta

import pendulum
from airflow.sdk import Param, dag, task, task_group
from daily_assets import finished

# The backend has its own venv because its SQLAlchemy 2.1 conflicts with Airflow's pins.
BACKEND_PYTHON = "/opt/job-scout/.venv/bin/python"
EXTERNAL = {"python": BACKEND_PYTHON, "expect_airflow": False, "expect_pendulum": False}
# One category at a time: each enrich launches Chromium for the Immigration NZ lookup.
ONE_AT_A_TIME = {**EXTERNAL, "max_active_tis_per_dagrun": 1}


DAILY = "0 17 * * *"  # all daily DAGs start together, Asia/Ho_Chi_Minh


def job_board_dag(source: str, title: str, schedule: str | None):
    """One source's run: discover -> reconcile -> enrich, per category."""

    @dag(
        dag_id=f"job_scout_{source}_daily",
        description=f"{title}: list jobs, reconcile, check employer eligibility.",
        schedule=schedule,  # None = manual runs only
        start_date=pendulum.datetime(2026, 11, 7, tz="Asia/Ho_Chi_Minh"),
        catchup=False,
        max_active_runs=1,
        default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
        # "all" = every enabled category the source covers; or the slug of one (e.g. ict-au).
        params={"category": Param("all", type="string", pattern="^[a-z0-9-]+$")},
        tags=["job-scout"],
    )
    def job_board_daily():
        @task.external_python(**EXTERNAL)
        def enabled_categories(category: str, source: str) -> list[str]:
            import asyncio

            from job_scout.core.logging import configure_logging
            from job_scout.scraper.phases import enabled_category_slugs

            configure_logging()
            return asyncio.run(
                enabled_category_slugs(None if category == "all" else category, source)
            )

        @task.external_python(**ONE_AT_A_TIME)
        def discover(category: str, source: str) -> str:
            import asyncio

            from job_scout.core.logging import configure_logging
            from job_scout.scraper.phases import discover_phase

            configure_logging()
            return asyncio.run(discover_phase(category, source))

        @task.external_python(**ONE_AT_A_TIME)
        def reconcile(category: str, scan_started_at: str, source: str) -> None:
            import asyncio

            from job_scout.core.logging import configure_logging
            from job_scout.scraper.phases import reconcile_phase

            configure_logging()
            asyncio.run(reconcile_phase(category, scan_started_at, source))

        @task.external_python(**ONE_AT_A_TIME)
        def enrich(category: str, source: str) -> None:
            import asyncio

            from job_scout.core.logging import configure_logging
            from job_scout.scraper.phases import enrich_phase

            configure_logging()
            summary = asyncio.run(enrich_phase(category, source))
            if summary.systemic_failure:
                raise RuntimeError(f"all {summary.failed} listing(s) failed enrichment")

        # A failed discovery stops only its own category's chain: a partial scan never reconciles.
        @task_group
        def sync(category: str):
            scan_started_at = discover(category, source)
            reconcile(category, scan_started_at, source) >> enrich(category, source)

        # The Discord summary waits for every source to succeed, so a failed run reports itself.
        @task.external_python(**EXTERNAL, trigger_rule="one_failed", retries=0)
        def alert(dag_id: str, started: str) -> None:
            import asyncio
            import time

            from job_scout.core.logging import configure_logging
            from job_scout.notifications.service import RunResult, notify_run

            configure_logging()
            asyncio.run(
                notify_run([RunResult(dag_id, "failed")], int(started), int(time.time()))
            )
            # This is the last task, so it must fail or Airflow would mark the run successful.
            raise RuntimeError(f"{dag_id} failed")

        done = finished(f"job_scout_{source}_daily")
        sync.expand(category=enabled_categories("{{ params.category }}", source)) >> done
        done >> alert(f"job_scout_{source}_daily", "{{ dag_run.start_date.timestamp() | int }}")

    return job_board_daily()


# SEEK is blocked with 403 (Cloudflare): manual runs only, until it is reachable again.
seek_daily = job_board_dag("seek", "SEEK", None)
employmenthero_daily = job_board_dag("employmenthero", "Employment Hero", DAILY)
indeed_daily = job_board_dag("indeed", "Indeed", DAILY)
glassdoor_daily = job_board_dag("glassdoor", "Glassdoor", DAILY)
jobbank_daily = job_board_dag("jobbank", "Job Bank (Canada)", DAILY)
arbeitnow_daily = job_board_dag("arbeitnow", "Arbeitnow (Germany and the Netherlands)", DAILY)
iamexpat_daily = job_board_dag("iamexpat", "IamExpat (Netherlands)", DAILY)
