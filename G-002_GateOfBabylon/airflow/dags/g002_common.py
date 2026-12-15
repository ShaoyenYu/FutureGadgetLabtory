from datetime import timedelta
import pendulum
from airflow.datasets import Dataset

FUND_INFO_DATASET = Dataset("g002://fund_info")

DEFAULT_ARGS = {
    "owner": "g002",
    "depends_on_past": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=3),
}

DEFAULT_START_DATE = pendulum.datetime(2026, 12, 15, tz="Asia/Shanghai")
