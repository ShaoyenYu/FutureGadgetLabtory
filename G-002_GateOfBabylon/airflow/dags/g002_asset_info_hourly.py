from airflow import DAG
from airflow.operators.bash import BashOperator
from g002_common import DEFAULT_ARGS, DEFAULT_START_DATE, FUND_INFO_DATASET

with DAG(
    dag_id="g002_asset_info_hourly",
    description="G-002 标的元数据采集（依赖 fund_info 完成后调度）",
    default_args=DEFAULT_ARGS,
    schedule=[FUND_INFO_DATASET],
    start_date=DEFAULT_START_DATE,
    catchup=False,
    max_active_runs=1,
    tags=["G-002", "eastmoney", "asset_info"],
) as dag:
    BashOperator(
        task_id="seed_asset_info",
        bash_command="bash /opt/airflow/g002/scripts/run_asset_info.sh ",
    )
