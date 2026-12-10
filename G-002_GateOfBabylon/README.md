# G-002 Gate of Babylon（基金数据宝库）

## 项目简介
G-002_GateOfBabylon 是一个基金数据抓取与入库工具集，提供东方财富全市场基金列表与每日净值（单位净值、累计净值）的并发抓取与批量入库能力，数据落库至 PostgreSQL。

## 主要功能
- **基金基础信息入库**：全量抓取全市场基金代码、名称与类型（`fundcode_search.js`）并批量 Upsert 至 `public.fund_info`。
- **每日净值并发抓取与异步写入**：基于线程池（`ThreadPoolExecutor`）与 `asyncio` 并发抓取指定日期区间的基金净值，同时并行调度数据库分批写入，并输出阶段性进度日志。
- **基金持仓与标的元数据采集**：按近 3 天公告披露窗口（`f10/JJGG`）或指定基金列表，并发抓取股票重仓、债券重仓与大类资产配置/现金占比；并支持从东方财富行情接口补全 `public.asset_info`（行业、市值、板块、上市日期）。
- **自动建表与触发器维护**：运行时自动执行 DDL 与 `_update_timestamp` 自动更新触发器。

## 技术栈
- Python 3.11+
- `httpx` / `psycopg2-binary` / `pydantic` / `PyYAML`
- PostgreSQL

## 目录结构
- `eastmoney/`
  - [eastmoney/seed_fund_info.py](eastmoney/seed_fund_info.py)：基金基础信息入库脚本
  - [eastmoney/seed_fund_nav_daily.py](eastmoney/seed_fund_nav_daily.py)：基金每日净值并发抓取与入库脚本
  - [eastmoney/seed_fund_holding.py](eastmoney/seed_fund_holding.py)：基金披露持仓并发抓取与入库脚本（默认近 3 天冗余采集）
  - [eastmoney/seed_asset_info.py](eastmoney/seed_asset_info.py)：标的元数据（`asset_info`）补全与入库脚本（默认近 3 天冗余采集）
  - `util/eastmoney.py`：东方财富基金字典与净值接口抓取逻辑
  - `util/holdings.py`：东方财富持仓（股票/债券/大类资产）与公告发现抓取逻辑
  - `util/assets.py`：东方财富标的行情元数据抓取逻辑
  - [eastmoney/requirements.txt](eastmoney/requirements.txt)：Python 依赖列表
- `schema/`
  - [schema/fund_info.sql](schema/fund_info.sql)：基金基础信息表结构与触发器
  - [schema/fund_nav_daily.sql](schema/fund_nav_daily.sql)：基金每日净值表结构与触发器
  - [schema/fund_holding.sql](schema/fund_holding.sql)：标的元数据、基金持仓报告与明细表结构与触发器
  - [schema/fund_ledger.sql](schema/fund_ledger.sql)：T-002 / G-001 基金交易账本表结构与触发器（`ledger` schema）
- `scripts/`
  - [scripts/run_hourly.sh](scripts/run_hourly.sh)：每小时净值同步脚本
  - [scripts/run_daily_holding.sh](scripts/run_daily_holding.sh)：每日近 3 天持仓与标的元数据冗余同步脚本

## 环境准备（venv）
```bash
python -m venv .venv
```

Windows PowerShell 激活并安装依赖：
```powershell
.venv\Scripts\Activate.ps1
pip install -r eastmoney/requirements.txt
```

## 配置说明
在 `eastmoney/config.yaml` 中配置数据库连接信息（该文件已加入 `.gitignore`，请勿提交真实凭据）：
```yaml
host: <your_host>
port: 5432
user: <your_user>
password: <your_password>
database: <your_database>
timezone: UTC
```

## 使用方式

### 1. 入库基金基础信息
```bash
python eastmoney/seed_fund_info.py --config eastmoney/config.yaml
```

### 2. 入库基金净值（指定日期区间）
```bash
python eastmoney/seed_fund_nav_daily.py --config eastmoney/config.yaml --start-date 2026-02-09 --end-date 2026-02-13
```

### 3. 按自然月逐月抓取（长区间推荐）
`--split-by-month` 把日期区间拆成自然月逐月抓取入库，每月独立输出 `done` 统计：
```bash
python eastmoney/seed_fund_nav_daily.py --config eastmoney/config.yaml --start-date 2026-01-01 --end-date 2026-12-31 --split-by-month
```

### 4. 全量或自定义并发参数抓取
`seed_fund_nav_daily.py` 支持通过 `--batch-size`（默认 200）、`--concurrency`（默认 20）、`--write-concurrency`（默认 5）、`--write-chunk-size`（默认 2000）、`--workers`（默认 10）调节抓取与写入并发度：
```bash
python eastmoney/seed_fund_nav_daily.py --config eastmoney/config.yaml --start-date 2020-01-01 --end-date 2026-02-24 --workers 10 --concurrency 20
```

### 5. 采集基金披露持仓（默认近 3 天冗余采集）
```bash
# 默认模式：扫描近 3 天披露定期报告的基金并回填持仓与 publish_date
python eastmoney/seed_fund_holding.py --config eastmoney/config.yaml

# 指定基金代码或全量采集
python eastmoney/seed_fund_holding.py --config eastmoney/config.yaml --fund-ids 110011,005827,510300
python eastmoney/seed_fund_holding.py --config eastmoney/config.yaml --all-funds
```

### 6. 采集/补全标的元数据 `asset_info`（默认近 3 天冗余采集）
```bash
# 默认模式：补全近 3 天更新或缺失 industry 的 STOCK 标的，并同步 CN 基金元数据
python eastmoney/seed_asset_info.py --config eastmoney/config.yaml

# 全量补全或仅补缺失 industry 的标的
python eastmoney/seed_asset_info.py --config eastmoney/config.yaml --all-assets
python eastmoney/seed_asset_info.py --config eastmoney/config.yaml --missing-only
```

### 7. 每日定时调度示例（Linux cron）
```cron
30 6 * * * /path/to/FutureGadgets/G-002_GateOfBabylon/scripts/run_daily_holding.sh >> /path/to/FutureGadgets/G-002_GateOfBabylon/logs/daily_holding.log 2>&1
```

## 数据表说明
- `public.fund_info`：基金代码、名称与类型（主键：`fund_id`）
- `public.fund_nav`：每日单位净值与累计净值（主键：`fund_id`, `date`；净值 `NUMERIC(14, 4)`）。由早期的 `fund_nav_daily` 改名而来，DDL 见 `schema/fund_nav_daily.sql`
- `public.asset_info`：标的静态元数据维表（主键：`asset_id`，如 `STOCK:SH:600519`、`BOND:CN:272400007`、`CASH:CNY`）
- `public.fund_holding_report`：基金持仓披露报告与大类资产配置表（主键：`fund_id`, `report_date`）
- `public.fund_holding_detail`：基金持仓标的明细表（主键：`fund_id`, `report_date`, `asset_id`）
- `ledger.funds`：账本基金维度表（主键：`fund_id`）
- `ledger.fund_name_aliases`：基金原始名称别名映射表（主键：`raw_name`）
- `ledger.fund_nav_cache`：账本基金净值缓存表（主键：`fund_id`, `nav_date`）
- `ledger.fund_transactions`：基金历史交易明细表（主键：`record_uid`）
- `ledger.sync_metadata`：账本同步元数据表（主键：`key`）
