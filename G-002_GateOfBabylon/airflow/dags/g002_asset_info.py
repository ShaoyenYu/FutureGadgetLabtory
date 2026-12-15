from airflow import DAG
from airflow.operators.bash import BashOperator
from g002_common import DEFAULT_ARGS, DEFAULT_START_DATE, HOURLY_SCHEDULE, wait_for_task_sensor

with DAG(
    dag_id="g002_asset_info",
    description="G-002 标的元数据采集（依赖 g002_fund_holding）",
    default_args=DEFAULT_ARGS,
    schedule=HOURLY_SCHEDULE,
    start_date=DEFAULT_START_DATE,
    catchup=False,
    max_active_runs=1,
    tags=["G-002", "eastmoney", "asset_info"],
) as dag:
    wait_for_fund_holding = wait_for_task_sensor(
        task_id="wait_for_fund_holding",
        external_dag_id="g002_fund_holding",
        external_task_id="seed_fund_holding",
    )

    seed_asset_info = BashOperator(
        task_id="seed_asset_info",
        bash_command="bash /opt/airflow/g002/scripts/run_asset_info.sh ",
    )

    wait_for_fund_holding >> seed_asset_info
