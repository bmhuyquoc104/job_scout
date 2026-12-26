"""The schedulers (Airflow, GitHub Actions) keep their own source lists; keep them in step."""

import re
from pathlib import Path

from job_scout.jobs.sources import JOB_SOURCES

ROOT = Path(__file__).parents[2]
BLOCKED = {"seek"}  # 403 (Cloudflare): no schedule until reachable again


def test_every_reachable_source_is_scheduled_in_airflow() -> None:
    daily = (ROOT / "airflow/dags/daily_assets.py").read_text()
    listed = set(re.findall(r'^\s+"job_scout_([a-z]+)_daily",', daily, re.M))
    dags = (ROOT / "airflow/dags/job_board_sync.py").read_text()

    assert listed == set(JOB_SOURCES) - BLOCKED
    assert set(re.findall(r'job_board_dag\(\s*"([a-z]+)"', dags)) == set(JOB_SOURCES)


def test_ci_scrapes_every_reachable_source_it_can() -> None:
    workflow = (ROOT / ".github/workflows/scrape.yml").read_text()
    matrix = re.search(r"source: \[([^\]]+)\]", workflow)
    assert matrix is not None

    # Glassdoor blocks GitHub's IPs, so it runs through Airflow only.
    assert set(matrix[1].split(", ")) == set(JOB_SOURCES) - BLOCKED - {"glassdoor"}
