from airflow import DAG
from airflow.operators.bash import BashOperator
from g002_common import DEFAULT_ARGS, DEFAULT_START_DATE, FUND_INFO_DATASET

with DAG(
    dag_id="g002_fund_info_hourly",
    description="G-002 东方财富全市场基金基础信息每小时采集（上游基线）",
    default_args=DEFAULT_ARGS,
    schedule="0 * * * *",
    start_date=DEFAULT_START_DATE,
    catchup=False,
    max_active_runs=1,
    tags=["G-002", "eastmoney", "fund_info"],
) as dag:
    BashOperator(
        task_id="seed_fund_info",
        bash_command="bash /opt/airflow/g002/scripts/run_fund_info.sh ",
        outlets=[FUND_INFO_DATASET],
    )
