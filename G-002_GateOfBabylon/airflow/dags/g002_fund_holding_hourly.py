from airflow import DAG
from airflow.operators.bash import BashOperator
from g002_common import DEFAULT_ARGS, DEFAULT_START_DATE, FUND_INFO_DATASET

with DAG(
    dag_id="g002_fund_holding_hourly",
    description="G-002 近3天基金披露持仓采集（依赖 fund_info 完成后调度）",
    default_args=DEFAULT_ARGS,
    schedule=[FUND_INFO_DATASET],
    start_date=DEFAULT_START_DATE,
    catchup=False,
    max_active_runs=1,
    tags=["G-002", "eastmoney", "fund_holding"],
) as dag:
    BashOperator(
        task_id="seed_fund_holding",
        bash_command="bash /opt/airflow/g002/scripts/run_fund_holding.sh ",
    )
