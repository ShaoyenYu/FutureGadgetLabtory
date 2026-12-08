# T-002 CMB Fund Exporter（招行 App 基金历史交易离线导出器）

针对招商银行 App 无基金历史交易对账单导出的痛点，基于 **ADB + Windows 原生 WinRT 离线 OCR + 飞书表格 API** 实现自动化采集、数学核验与飞书多维/电子表格同步。

## 核心优化（相对初代脚本）

| 环节 | 初代做法 | 优化后做法 | 收益 |
|---|---|---|---|
| 截图传输 | 落盘 `PNG` / `screencap` 原始流 | `adb exec-out screencap -p` 直入 .NET `MemoryStream` | 零磁盘 I/O，无文件锁冲突 |
| 文字识别 | 逐张保存文件 + 多模型对照 / 视觉看图 | `InMemoryRandomAccessStream` → `Windows.Media.Ocr (zh-Hans-CN)` | 单帧 OCR ~160ms，正常路径 **0 视觉 Token** |
| 页面状态 | 每步 `uiautomator dump` (~2.4s/次) | 直接复用 OCR 标题坐标识别 `历史交易` / `基金交易详情` | 省去 ~2.4s/笔 |
| 日期定位 | 从头逐页慢滑跳过目标范围外记录 | Fast-Seek 快速跨越日期区间 + 边界回退对齐 | 快速直达目标确认日期区间 |
| 断点续传 | 全量内存拼接，中途中断即丢失 | 每笔校验通过即追加写入 `.cache/*.jsonl`，重跑自动去重续采 | 锁屏/断连可无损续传 |
| 飞书写入 | 固定 200 行默认表格、手动分批与格式修补 | 自动扩行 (`dimension_range`)、`@` 合同号文本保真、回读全量校验 + 私聊交付 | 22 位合同号零科学计数法失真 |

## 文件说明

- `adb_ocr_collector.ps1`: 手机端免 Root ADB 翻页 + 内存流 WinRT OCR 采集器（含 `-SelfTestOcr`、`-PreflightOnly`）。
- `feishu_sheet_sync.py`: 飞书电子表格幂等同步脚本（支持新建 Tab、超 200 行自动扩容、失败行底色标红、全量回读核验、私聊发送）。
- `run_export.py`: 统一编排入口与离线单测套件（`--self-test`、`--preflight`、全量导出 + 同步）。
- `.cache/`: 本地运行缓存（已通过 `.gitignore` 忽略，存放 JSONL 断点数据与临时异常截图，不入库）。

## 快速使用

### 1. 离线自检（无需手机进入目标范围）

```bash
python T-002_CMB_Fund_Exporter/run_export.py --self-test
```

### 2. 检查手机连接与页面状态

```bash
python T-002_CMB_Fund_Exporter/run_export.py --preflight
```

### 3. 采集指定确认日期区间并同步飞书表格

```bash
python T-002_CMB_Fund_Exporter/run_export.py ^
  --start-date 2026-12-01 --end-date 2026-12-07 ^
  --spreadsheet-token <SPREADSHEET_TOKEN> ^
  --tab-title "1201-1207明细" ^
  --deliver-email <WORK_EMAIL>
```

## 注意事项

- 手机需开启「USB 调试」与「禁止权限监控」，并手动解锁进入招行 App「历史交易」页面（脚本绝不绕过锁屏或登录验证）。
- 所有个人数据、表格 Token 与工作邮箱均通过 CLI 参数传入，禁止写入仓库受控文件。
