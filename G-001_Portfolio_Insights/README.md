# G-001 Portfolio Insights（基金组合洞察）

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
- [start.bat](start.bat)：Windows 一键启动脚本（同时拉起后端与前端开发服务器）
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

### 方式一：Windows 一键启动
在项目根目录下运行：
```bat
start.bat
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
