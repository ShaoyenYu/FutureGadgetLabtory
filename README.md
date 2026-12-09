# FutureGadgetLab（未来道具实验室）
![未来道具研究所](./cover.png)

受《命运石之门》中“未来道具研究所”启发，本仓库旨在与 AI 协作快速孵化和验证稀奇古怪的点子，探索人机共创的能力边界。这里的每个子项目都对应一件“未来道具”或配套基础设施/效率工具：小而快、敢试错、能落地。

## 愿景与原则
- 快速实验：以最小可行原型（MVP）验证想法
- 人机协作：充分利用 AI 协助编码、设计与迭代
- 组合复用：优先选用成熟栈，模块化、可复用
- 可运行即价值：每个道具都能在本地跑起来

## 子项目清单

### G 系列（未来道具原型）
- **G-001 Portfolio Insights（基金组合洞察）**
  - 功能：基金组合录入、指标计算（Return / Sharpe / Max Drawdown）、趋势图与表格交互、重仓股穿透分析、CSV 导入导出、隐私字段一键隐藏
  - 技术栈：前端 Vue 3 + Vite + ECharts；后端 Python FastAPI
  - 快速开始：Windows 可直接运行 `.\G-001_Portfolio_Insights\g001.ps1`（一键切换后台启停）
  - 文档：[G-001_Portfolio_Insights/README.md](G-001_Portfolio_Insights/README.md)

- **G-002 Gate of Babylon（基金数据宝库）**
  - 功能：并发抓取东方财富基金列表与每日净值（单位/累计），异步批量落库到 PostgreSQL
  - 技术栈：Python 脚本（`ThreadPoolExecutor` + `asyncio` + `httpx`）；PostgreSQL
  - 文档：[G-002_GateOfBabylon/README.md](G-002_GateOfBabylon/README.md)

- **G-003 Nantong Long Card（南通长牌记忆训练）**
  - 功能：以南通长牌牌面为素材的图像记忆/识别训练（含切图脚本、随机出题与答案校验）
  - 技术栈：后端 Python FastAPI；前端 Next.js 16 (App Router) + React 19 + Tailwind CSS 4
  - 快速开始：Windows 可运行 `G-003_Nantong_Long_Card/start_app.bat`
  - 文档：[G-003_Nantong_Long_Card/README.md](G-003_Nantong_Long_Card/README.md)

- **G-004 PlantVSZombie（Rust 版植物大战僵尸原型）**
  - 功能：基于程序化像素风美术的 5×9 草坪塔防原型（向日葵产阳光、豌豆射手攻击僵尸）
  - 技术栈：Rust + Bevy 0.13
  - 快速开始：在目录内执行 `cargo run`
  - 文档：[G-004_PlantVSZombie/README.md](G-004_PlantVSZombie/README.md)

- **G-005 FetchV Rust（流媒体嗅探与下载工具）**
  - 功能：通过 Chrome 监听页面网络响应捕获 `.m3u8` / `.mp4` 流媒体链接并多线程并发下载
  - 技术栈：Rust + `eframe`/`egui` + `headless_chrome` + `tokio` + `reqwest`
  - 快速开始：在目录内执行 `cargo run`
  - 文档：[G-005_fetchv_rust/README.md](G-005_fetchv_rust/README.md)

### I 系列（基础设施）
- **I-001 FinDB（金融数据 PostgreSQL 基础设施）**
  - 功能：基于 Docker 的 PostgreSQL 16 容器化配置与 Windows 管理脚本，支撑基金数据存储
  - 技术栈：Docker + PostgreSQL 16 + Windows Batch
  - 快速开始：在目录内使用 `manage_db.bat start` 启动数据库容器
  - 文档：[I-001_FinDB/README.md](I-001_FinDB/README.md)

### T 系列（效率工具）
- **T-001 K380 FN Toggle（罗技 K380 FN 键切换工具）**
  - 功能：通过 HID 协议在「F1–F12 标准模式」与「多媒体键模式」之间一键交替切换
  - 技术栈：Rust + `hidapi`
  - 快速开始：在目录内执行 `cargo build --release` 后运行生成的可执行文件
  - 文档：[T-001_K380_fn_toggle/README.md](T-001_K380_fn_toggle/README.md)

- **T-002 CMB Fund Exporter（招行基金历史交易导出器）**
  - 功能：通过 ADB + Windows WinRT 内存流离线 OCR 采集招行 App 基金历史交易明细并同步飞书电子表格
  - 技术栈：PowerShell 5.1 (WinRT OCR) + Python + ADB + `lark-cli`
  - 快速开始：先运行 `python T-002_CMB_Fund_Exporter/run_export.py --self-test` 与 `--preflight`
  - 文档：[T-002_CMB_Fund_Exporter/README.md](T-002_CMB_Fund_Exporter/README.md)

### X 系列（创意交互 / 游戏实验）
- **X-001 DuoSnake（双人贪吃蛇）**
  - 功能：支持双人本地同屏对战/合作、HP 与复活机制、动态炸弹陷阱与糖果可爱像素风的跨端贪吃蛇游戏
  - 技术栈：Rust + Bevy 0.14（支持 Web WASM / Desktop / Android / iOS 架构）
  - 快速开始：桌面端 `cargo run`，Web 端 `trunk serve`
  - 文档：[X-001_DuoSnake/README.md](X-001_DuoSnake/README.md)

## 如何开始
- 选择一个感兴趣的子项目，阅读其目录下的 `README.md` 并按步骤运行
- 常用环境
  - Node.js（Vite/Next.js 项目建议 18+）
  - Python 3.11+（FastAPI 与数据脚本）
  - Rust（通过 `rustup` 安装工具链；WebAssembly 需额外安装 `wasm32-unknown-unknown` 与 `trunk`）
  - Docker（用于运行 `I-001_FinDB` 等基础设施容器）
- 推荐做法
  - Python 使用 `venv` 隔离依赖
  - 前端使用包管理器（`npm` / `pnpm` / `yarn`）安装依赖并运行开发服务器

## 风格与协作约定
- 以运行效果为先，保持目录清晰与脚手架简洁
- 子项目内自带最小可用脚本（如 `start*.bat`、`scripts/`）与 `README.md`
- 不在仓库存放敏感信息；连接配置等通过本地未纳入版本控制的文件管理

## 许可证
- 以各子项目目录下的声明为准（若未声明则默认保留所有权利）

---

感谢加入未来道具实验室！愿每一次小步快跑，都能把灵感变成可运行的“道具”。
