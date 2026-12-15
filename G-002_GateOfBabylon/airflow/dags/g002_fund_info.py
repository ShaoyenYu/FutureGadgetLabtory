from airflow import DAG
from airflow.operators.bash import BashOperator
from g002_common import DEFAULT_ARGS, DEFAULT_START_DATE, HOURLY_SCHEDULE

with DAG(
    dag_id="g002_fund_info",
    description="G-002 东方财富全市场基金基础信息采集（上游基线）",
    default_args=DEFAULT_ARGS,
    schedule=HOURLY_SCHEDULE,
    start_date=DEFAULT_START_DATE,
    catchup=False,
    max_active_runs=1,
    tags=["G-002", "eastmoney", "fund_info"],
) as dag:
    BashOperator(
        task_id="seed_fund_info",
        bash_command="bash /opt/airflow/g002/scripts/run_fund_info.sh ",
    )
