from datetime import timedelta
import pendulum
from airflow.sensors.external_task import ExternalTaskSensor

DEFAULT_ARGS = {
    "owner": "g002",
    "depends_on_past": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=3),
}

DEFAULT_START_DATE = pendulum.datetime(2026, 12, 15, tz="Asia/Shanghai")
HOURLY_SCHEDULE = "0 * * * *"


def wait_for_fund_info_sensor() -> ExternalTaskSensor:
    return ExternalTaskSensor(
        task_id="wait_for_fund_info",
        external_dag_id="g002_fund_info",
        external_task_id="seed_fund_info",
        allowed_states=["success"],
        failed_states=["failed", "skipped"],
        mode="reschedule",
        poke_interval=15,
        timeout=1800,
    )
