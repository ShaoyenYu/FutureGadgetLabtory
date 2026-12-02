# G-005 FetchV Rust（流媒体嗅探与下载桌面工具）

使用 Rust 构建的轻量级桌面视频嗅探与下载原型工具，结合无头/可视化浏览器监听页面网络响应中的 `.m3u8` / `.mp4` 流媒体链接，并支持多线程并发下载分片。

## 主要功能
- **浏览器流媒体嗅探**：输入目标网页 URL 并启动 Chrome 浏览器窗口，自动捕获响应中的 `.m3u8` 与 `.mp4` 资源地址并展示在检测列表中。
- **MP4 / HLS(m3u8) 下载**：支持直链 `.mp4` 流式下载，以及 `.m3u8` 分片列表解析与异步并发下载合并为 `.ts` 文件。
- **并发与路径配置**：通过桌面 GUI 自定义输出目录、并发线程数（1–32）并实时查看下载进度与速率（MB/s）。

## 技术栈
- Rust 2021
- GUI：`eframe` / `egui` + `rfd`（系统目录选择）
- 嗅探：`headless_chrome`
- 下载与异步：`tokio` + `reqwest` + `url` + `futures-util`

## 目录结构
- [Cargo.toml](Cargo.toml)：Crate 配置与依赖
- [src/main.rs](src/main.rs)：Tokio 运行时与 `eframe` 窗口入口
- [src/app.rs](src/app.rs)：GUI 界面、状态更新与任务调度
- [src/sniffer.rs](src/sniffer.rs)：Chrome 响应监听与流媒体 URL 捕获
- [src/downloader.rs](src/downloader.rs)：MP4 / m3u8 分片并发下载逻辑

## 环境要求
- 已安装 Rust 工具链（推荐使用 `rustup`）
- 本机已安装 Google Chrome 或 Chromium（供 `headless_chrome` 调起）

## 构建与运行
```bash
cargo run
```
或构建 Release 版本：
```bash
cargo build --release
```
