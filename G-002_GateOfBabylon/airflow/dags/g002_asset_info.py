from airflow import DAG
from airflow.operators.bash import BashOperator
from g002_common import DEFAULT_ARGS, DEFAULT_START_DATE, HOURLY_SCHEDULE, wait_for_fund_info_sensor

with DAG(
    dag_id="g002_asset_info",
    description="G-002 标的元数据采集（依赖 g002_fund_info）",
    default_args=DEFAULT_ARGS,
    schedule=HOURLY_SCHEDULE,
    start_date=DEFAULT_START_DATE,
    catchup=False,
    max_active_runs=1,
    tags=["G-002", "eastmoney", "asset_info"],
) as dag:
    wait_for_fund_info = wait_for_fund_info_sensor()

    seed_asset_info = BashOperator(
        task_id="seed_asset_info",
        bash_command="bash /opt/airflow/g002/scripts/run_asset_info.sh ",
    )

    wait_for_fund_info >> seed_asset_info
