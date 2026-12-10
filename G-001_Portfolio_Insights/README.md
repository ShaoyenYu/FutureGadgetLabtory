# G-001 Portfolio Insights（基金组合洞察）

## 净值接口 v2 实现与回归（2026-12-10）

**结论：已完成 G-002 PostgreSQL 净值接口 v2（`GET /api/v2/fund/{code}`、`POST /api/v2/portfolio`）并修复 2 项现有回归缺陷；v1 接口保留不动，前端暂未切换。**

### 数据源与兼容性

- 当前 `GET /api/fund/{code}` 和 `POST /api/portfolio` 通过东方财富读取净值；前端组合分析调用后者，仅增加单基金 v2 不会改变页面的数据源。
- G-002 的 PostgreSQL `public.fund_nav` 已包含 `fund_id`、`date`、`net_asset_value`、`accumulated_asset_value`，可以映射为现有响应的 `fund_code`、`date`、`value`、`cumulative_value`。
- G-001 的 `services/ledger_sync.py` 已具备 G-002 连接配置读取逻辑，默认读取 `G-002_GateOfBabylon/eastmoney/config.yaml`，支持 `G002_PG_CONFIG_PATH` 覆盖。配置和凭据不能返回给接口调用方。
- 本次只读核验：27,155,508 条记录、21,547 只基金，日期范围 2010-01-04 至 2026-12-10；单位净值 NULL 为 0 条，累计净值 NULL 为 14,178 条。全表日期范围不代表每只基金的覆盖范围。
- 基金 `000001`、`110011` 最新记录为 2026-12-10，`015202` 为 2026-12-09；不同基金的披露日期不完全一致。
- 现有主键索引 `fund_nav_daily_pkey (fund_id, date)` 可支持按代码与日期范围查询，无需为此修改 G-002 表结构。

### v2 接口契约（已实现）

- 新增 `GET /api/v2/fund/{code}` 与 `POST /api/v2/portfolio`，保留现有业务字段与日期升序；代码按字符串处理，保留前导零。
- `clients/g002_nav.py` 通过 `ThreadedConnectionPool`（`minconn=1, maxconn=8`）在线程池执行参数化只读事务（`BEGIN READ ONLY` + `SET LOCAL statement_timeout = 15000`），组合请求使用 `fund_id = ANY(%s)` 单条批量查询，并在应用关闭时释放连接池。
- 日期区间包含首尾两天，沿用当前默认近 365 天及未来结束日期截断到服务器当天的规则。
- 空结果返回 404；数据库不可用返回 503（不回退东方财富、不泄露配置或凭据）。
- 累计净值缺失保持 `null`；组合点位缺失任一持仓累计净值时 `performance_value` / `normalized_value` 返回 `null`，并由 `portfolio.cumulative_complete` 标记是否完整。
- `POST /api/v2/portfolio` 支持 `align_mode`：默认 `forward_fill`（从所有持仓均有首条净值的重叠起点起，对滞后基金沿用最近一次已披露净值并在 `carried_forward_codes` 标出，避免虚假回撤），可选 `common_dates`（严格交集日期）。
- `backend/requirements.txt` 已补齐 `psycopg2-binary`、`PyYAML`。

### 性能对比（1 年 × 30 只基金，2025-12-10 ~ 2026-12-10）

- 抽样 30 只活跃基金共 7,288 条净值，G-002 PostgreSQL 与东方财富 API **30/30 只基金、7,288/7,288 条记录 100% 一致**：
  - **G-002 批量 SQL（热连/连接池）**：中位 **0.056s**（0.048s–0.071s，相对 v1 加速约 **602×**）
  - **G-002 批量 SQL（冷连含建连）**：**0.380s**（相对 v1 加速约 **89×**）
  - **G-002 逐只循环 30 条 SQL（热连）**：**0.462s**
  - **东方财富 API v1 并发**：**33.696s**

### 回归结果

- 离线回归（`test_fund_data.py` + `test_ledger.py`）：全部通过（含新增 `TestNavV2Endpoints` 与已修复的 2 项原失败用例）。
- 只读实时集成测试（`test_g002_nav_integration.py`）：全部通过（含主键索引校验、抽样对账及 v2 FastAPI `TestClient` 端到端查询）。
- 已修复的 2 项原缺陷：
  1. `parse_fund_records` 兼容 `LJJZ` 为 `None` / `""`，返回 `cumulative_value: null` 而非 500。
  2. `clients/fund_nav.py` 在多页抓取出现 `page_errors` 时返回明确错误，不再将残缺历史当作成功响应。

在仓库根目录运行离线回归（2 项真实连接测试默认跳过）：

```powershell
python -B -m unittest discover -s G-001_Portfolio_Insights/backend/tests -v
```

显式启用只读真实连接测试（需要数据库与东方财富网络访问权限）：

```powershell
$env:G001_TEST_LIVE_NAV = '1'
python -B -m unittest discover -s G-001_Portfolio_Insights/backend/tests -p test_g002_nav_integration.py -v
Remove-Item Env:G001_TEST_LIVE_NAV
```

未来道具研究所的第一个实验作品。G-001 Portfolio Insights 是一款面向公募基金组合分析与重仓穿透的 Web 应用，基于东方财富接口聚合净值与持仓数据，生成可交互的资产趋势图、风险收益指标以及组合重仓股穿透分析报告。

## 主要功能
- **基金搜索**：按部分基金代码或名称查找基金。`GET /api/fund-search?q=...` 代理东方财富 `FundSearchAPI.ashx`（`m=1`、`key=关键词`），从返回的候选中筛选公募基金（`CATEGORY=700`）；结果不是全量基金清单，不会修改持仓。
- **组合录入与管理**：支持基金代码与份额的录入、增删、排序、本地持久化与清空。
- **核心指标计算**：展示 Return Ratio、Sharpe Ratio、Max Drawdown 与回撤天数等指标。
- **趋势图可视化**：基于 ECharts 的资产趋势曲线，支持单位净值/累计净值切换、回撤区间标注与末尾点数值标注。
- **重仓股穿透分析**：通过 `POST /api/portfolio/holdings` 穿透组合内基金重仓股，提供市场暴露（美股 / A股 / 港股）、行业分布、前十大个股集中度、重叠重仓股统计及自动生成的风格标签与洞察。
- **表格交互与导入导出**：支持列宽拖拽调整、三态排序、CSV 导入与导出。
- **主题与隐私**：支持深浅色主题切换，支持一键隐藏 Total Amount、Position、Shares 等敏感字段。

## 技术栈
- **前端**：Vue 3 + Vite + ECharts + Axios
- **后端**：Python + FastAPI + Uvicorn + HTTPX + Pydantic

## 目录结构
- [g001.ps1](g001.ps1)：Windows PowerShell 一键启停与后台服务管理脚本（同时支持无参切换、前/后台模式与自动依赖检查）
- `backend/`：FastAPI 后端服务
  - [backend/main.py](backend/main.py)：应用入口、CORS 与静态资源挂载
  - `backend/api/`：`fund_data.py`、`fund_info.py`、`fund_holdings.py` 接口路由
  - `backend/util/eastmoney.py`：东方财富数据抓取与解析工具
  - [backend/requirements.txt](backend/requirements.txt)：Python 依赖列表
- `frontend-vue/`：Vue 3 + Vite 前端应用
  - [frontend-vue/package.json](frontend-vue/package.json)：前端依赖与脚本
  - `frontend-vue/src/App.vue`：主页面（组合表格、趋势图、导入导出）
  - `frontend-vue/src/components/HoldingsAnalysis.vue`：重仓股穿透分析组件

## 环境要求
- Python 3.11+
- Node.js 18+

## 快速开始

### 方式一：Windows 一键启停（推荐）
在项目根目录下使用 PowerShell 运行（也支持 `. .\g001.ps1` 点源方式）：
```powershell
# 无参自动切换：未启动则后台启动，已启动则关闭
.\g001.ps1
. .\g001.ps1

# 显式指定动作与选项
.\g001.ps1 start               # 后台启动（自动检测并安装缺失依赖）
.\g001.ps1 stop                # 停止服务
.\g001.ps1 restart             # 重启服务
.\g001.ps1 status              # 查看运行状态
.\g001.ps1 start -Foreground   # 前台新窗口启动（简写 -fg）
.\g001.ps1 start -Install      # 强制重新安装依赖后启动
```

### 方式二：手动启动（Windows / Linux / macOS）
1. 启动后端：
```bash
cd backend
pip install -r requirements.txt
python -m uvicorn main:app --reload --host 0.0.0.0 --port 8000 --log-level info --log-config logging.json
```

2. 启动前端：
```bash
cd frontend-vue
npm install
npm run dev
```
