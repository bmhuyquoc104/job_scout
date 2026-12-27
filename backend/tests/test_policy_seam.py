from dataclasses import fields

from job_scout.green_list.sync import SyncSummary
from job_scout.notifications.service import PolicyResult


def test_the_monthly_dag_can_hand_every_sync_count_to_the_notification() -> None:
    # airflow/dags/green_list_sync.py joins the two with PolicyResult(**summary).
    sent = {field.name for field in fields(SyncSummary)} | {"country"}

    assert {field.name for field in fields(PolicyResult)} == sent
