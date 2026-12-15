from airflow import DAG
from airflow.operators.bash import BashOperator
from g002_common import DEFAULT_ARGS, DEFAULT_START_DATE, FUND_INFO_DATASET

with DAG(
    dag_id="g002_eastmoney_sync",
    description="G-002 东方财富基金基础信息、每日净值与持仓采集",
    default_args=DEFAULT_ARGS,
    schedule="0 * * * *",
    start_date=DEFAULT_START_DATE,
    catchup=False,
    max_active_runs=1,
    tags=["G-002", "eastmoney"],
) as dag:
    seed_fund_info = BashOperator(
        task_id="seed_fund_info",
        bash_command="bash /opt/airflow/g002/scripts/run_fund_info.sh ",
        outlets=[FUND_INFO_DATASET],
    )

    seed_fund_nav = BashOperator(
        task_id="seed_fund_nav",
        bash_command="bash /opt/airflow/g002/scripts/run_fund_nav.sh ",
    )

    seed_fund_holding = BashOperator(
        task_id="seed_fund_holding",
        bash_command="bash /opt/airflow/g002/scripts/run_fund_holding.sh ",
    )

    seed_fund_info >> [seed_fund_nav, seed_fund_holding]
