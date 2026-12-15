from airflow import DAG
from airflow.operators.bash import BashOperator
from g002_common import DEFAULT_ARGS, DEFAULT_START_DATE, HOURLY_SCHEDULE, wait_for_fund_info_sensor

with DAG(
    dag_id="g002_fund_holding",
    description="G-002 近3天基金披露持仓采集（依赖 g002_fund_info）",
    default_args=DEFAULT_ARGS,
    schedule=HOURLY_SCHEDULE,
    start_date=DEFAULT_START_DATE,
    catchup=False,
    max_active_runs=1,
    tags=["G-002", "eastmoney", "fund_holding"],
) as dag:
    wait_for_fund_info = wait_for_fund_info_sensor()

    seed_fund_holding = BashOperator(
        task_id="seed_fund_holding",
        bash_command="bash /opt/airflow/g002/scripts/run_fund_holding.sh ",
    )

    wait_for_fund_info >> seed_fund_holding
