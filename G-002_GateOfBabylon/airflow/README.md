# G-002 Airflow 编排与迁移部署说明

## 1. 目录结构与维护原则
- **代码与 DAG 唯一来源（Git 管理）**：
  - `../scripts/`：拆分后的单职责采集脚本（`run_fund_info.sh`、`run_fund_nav.sh`、`run_fund_holding.sh`、`run_asset_info.sh`）
  - `dags/`：Airflow DAG 定义，直接通过相对路径挂载进容器（`./dags:/opt/airflow/dags`）
  - `docker-compose.yml`：Airflow 编排配置（`LocalExecutor` + `postgres:16-alpine`），通过 `../:/opt/airflow/g002:ro` 挂载 G-002 代码
  - `.env.example`：环境变量模板（已入库）
  - `deploy.sh`：幂等部署脚本（自动生成 `.env`、初始化目录权限并启动服务）
- **环境隔离（不入 Git）**：
  - `.env`：存放宿主机专属密钥与访问地址（`POSTGRES_PASSWORD`、`FERNET_KEY`、`AIRFLOW_ADMIN_PASSWORD`、`AIRFLOW_BASE_URL`），已加入 `.gitignore`，`git pull` 不会覆盖。
  - `../eastmoney/config.yaml`：PostgreSQL 业务库连接配置，已加入 `.gitignore`。
  - `${AIRFLOW_DATA_DIR:-/opt/airflow}/{logs,plugins}` 与 Docker volume `postgres-db-volume`：持久化日志与 Airflow 元数据。

## 2. DAG 依赖关系（`0 * * * *` + `ExternalTaskSensor`）
4 个 DAG 均为独立 DAG，统一按 `0 * * * *` 调度：
- `g002_fund_info`：采集全市场基金列表（`seed_fund_info`）。
- `g002_fund_nav`：`wait_for_fund_info >> seed_fund_nav`（通过 `ExternalTaskSensor` 等待同周期 `g002_fund_info.seed_fund_info` 成功后执行）。
- `g002_fund_holding`：`wait_for_fund_info >> seed_fund_holding`（通过 `ExternalTaskSensor` 等待同周期 `g002_fund_info.seed_fund_info` 成功后执行）。
- `g002_asset_info`：`wait_for_fund_holding >> seed_asset_info`（通过 `ExternalTaskSensor` 等待同周期 `g002_fund_holding.seed_fund_holding` 成功后执行，状态与其他 DAG 隔离）。

## 3. 日常更新流程（远程服务器只 `git pull`）
1. 在本地修改 `scripts/` 或 `airflow/dags/` 并 `git push`。
2. 在远程服务器执行：
   ```bash
   cd /root/projects/FutureGadgetLabtory
   git pull --ff-only
   ```
   - 仅修改 DAG 或采集脚本时，Airflow 会自动热加载，无需重启容器。
   - 若修改了 `docker-compose.yml`，再执行一次 `./G-002_GateOfBabylon/airflow/deploy.sh`。

## 4. 迁移到新服务器的一键部署步骤
1. 安装 Docker 与 Docker Compose v2。
2. 克隆仓库并放入 `G-002_GateOfBabylon/eastmoney/config.yaml`。
3. 运行部署脚本：
   ```bash
   cd FutureGadgetLabtory/G-002_GateOfBabylon/airflow
   chmod +x deploy.sh ../scripts/*.sh
   ./deploy.sh
   ```
   首次运行会自动从 `.env.example` 生成 `.env`（含随机密钥与管理员密码）；如需通过 Nginx 子路径暴露外网，可按需修改 `.env` 中的 `AIRFLOW_BASE_URL` 并重启 `airflow-webserver`。
