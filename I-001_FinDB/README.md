# I-001 FinDB（金融数据 PostgreSQL 基础设施）

基于 Docker 的 PostgreSQL 16 数据库容器化配置与 Windows 管理脚本，用于为本仓库内的金融/基金实验项目（如 `G-002_GateOfBabylon`）提供统一的本地或宿主机持久化数据库环境。

## 主要功能
- **标准化镜像配置**：基于 `postgres:16`，默认时区设置为 `Etc/UTC`。
- **一键生命周期管理**：通过 `manage_db.bat` 封装构建、启动、停止、重启、删除、查看日志与进入容器 Shell 等常用操作。
- **镜像加速支持**：支持临时或持久化配置 `DOCKER_MIRROR` 环境变量以加速基础镜像拉取。
- **基础表结构**：随仓库附带 `public.fund_info` 初始化 SQL。

## 技术栈
- Docker
- PostgreSQL 16
- Windows Batch (`manage_db.bat`)

## 目录结构
- [Dockerfile](Dockerfile)：PostgreSQL 16 基础镜像与时区定义
- [manage_db.bat](manage_db.bat)：Windows Docker 容器管理脚本
- [sql/fund_info.sql](sql/fund_info.sql)：基金基础信息表结构与更新时间触发器 DDL

## 环境要求
- Windows 10/11（使用 `manage_db.bat`）
- Docker Desktop 或兼容的 Docker Engine（需处于运行状态）

## 配置说明
在使用前，请根据本地环境检查并修改 [manage_db.bat](manage_db.bat) 中的配置变量（切勿将真实密码或个人路径提交到公共仓库）：
- `DB_PORT`：宿主机映射端口（默认 `5432`）
- `DB_USER`：数据库用户名（默认 `postgres`）
- `DB_PASSWORD`：数据库密码（请替换为 `<your_password>`）
- `DB_NAME`：默认数据库名（默认 `fin_db`）
- `HOST_DATA_PATH`：宿主机数据持久化目录（请替换为 `<host_data_path>`）

## 使用方式
在 `I-001_FinDB` 目录下运行 `manage_db.bat`：
```bat
manage_db.bat build           :: 构建镜像
manage_db.bat start           :: 创建或启动容器（自动挂载数据卷）
manage_db.bat stop            :: 停止容器
manage_db.bat restart         :: 重启容器
manage_db.bat remove          :: 强制移除容器
manage_db.bat logs            :: 实时查看容器日志
manage_db.bat shell           :: 进入容器 bash 终端
manage_db.bat pull            :: 拉取基础镜像
manage_db.bat mirror <DOMAIN>         :: 当前会话设置 Docker 镜像源
manage_db.bat mirror-persist <DOMAIN> :: 持久化 Docker 镜像源到用户环境变量
```
