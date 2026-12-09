# G-002 Gate of Babylon（基金数据宝库）

## 项目简介
G-002_GateOfBabylon 是一个基金数据抓取与入库工具集，提供东方财富全市场基金列表与每日净值（单位净值、累计净值）的并发抓取与批量入库能力，数据落库至 PostgreSQL。

## 主要功能
- **基金基础信息入库**：全量抓取基金代码与名称并批量 Upsert 至 `public.fund_info`。
- **每日净值并发抓取与异步写入**：基于线程池（`ThreadPoolExecutor`）与 `asyncio` 并发抓取指定日期区间的基金净值，同时并行调度数据库分批写入，并输出阶段性进度日志。
- **自动建表与触发器维护**：运行时自动执行 DDL 与 `_update_timestamp` 自动更新触发器。

## 技术栈
- Python 3.11+
- `httpx` / `psycopg2-binary` / `pydantic` / `PyYAML`
- PostgreSQL

## 目录结构
- `eastmoney/`
  - [eastmoney/seed_fund_info.py](eastmoney/seed_fund_info.py)：基金基础信息入库脚本
  - [eastmoney/seed_fund_nav_daily.py](eastmoney/seed_fund_nav_daily.py)：基金每日净值并发抓取与入库脚本
  - `util/eastmoney.py`：东方财富接口抓取逻辑
  - [eastmoney/requirements.txt](eastmoney/requirements.txt)：Python 依赖列表
- `schema/`
  - [schema/fund_info.sql](schema/fund_info.sql)：基金基础信息表结构与触发器
  - [schema/fund_nav_daily.sql](schema/fund_nav_daily.sql)：基金每日净值表结构与触发器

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

## 数据表说明
- `public.fund_info`：基金代码与名称（主键：`fund_id`）
- `public.fund_nav`：每日单位净值与累计净值（主键：`fund_id`, `date`；净值 `NUMERIC(14, 4)`）。由早期的 `fund_nav_daily` 改名而来，DDL 见 `schema/fund_nav_daily.sql`
