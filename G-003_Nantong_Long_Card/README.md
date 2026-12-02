# G-003 Nantong Long Card（南通长牌记忆训练）

一款以南通长牌牌面为素材的图像记忆与识别训练应用。项目包含离线牌面切图整理脚本与前后端分离的在线练习应用：后端随机抽取牌面并生成干扰选项与答案校验，前端提供图片展示、选项辅助与输入作答交互。

## 主要功能
- **随机牌面出题**：后端从静态牌面库中随机抽取一张长牌，并生成 3 个干扰选项（`GET /api/card/random`）。
- **作答与校验**：支持手动输入牌名或点击候选牌名快速填充，提交后由后端校验（`POST /api/check`），答对后自动切换下一题，支持显示答案提示。
- **牌面图像处理脚本**：提供基于 OpenCV 的自动/手动切图与批量归档脚本，用于从整张牌面大图中提取单张训练素材。

## 技术栈
- **后端**：Python + FastAPI + Uvicorn
- **前端**：Next.js 16 (App Router) + React 19 + TypeScript + Tailwind CSS 4
- **图像处理脚本**：Python + OpenCV + NumPy

## 目录结构
- [start_app.bat](start_app.bat)：Windows 一键启动前后端脚本
- `memory_app/`
  - `backend/`：FastAPI 服务（[main.py](memory_app/backend/main.py)、[requirements.txt](memory_app/backend/requirements.txt)、`static/images/` 牌面图库）
  - `frontend/`：Next.js 前端应用（[package.json](memory_app/frontend/package.json)、[app/page.tsx](memory_app/frontend/app/page.tsx)）
  - `assets/`：牌面资源目录
- `scripts/`：切图与素材整理脚本（`slicer.py`、`manual_slice.py`、`copy_images.py`、`list_slices.py`）
- [check_img.py](check_img.py)：图片检查脚本

## 环境要求
- Python 3.11+
- Node.js 18+

## 快速开始

### 方式一：Windows 一键启动
确保已安装前后端依赖后，在项目根目录运行：
```bat
start_app.bat
```

### 方式二：手动启动
1. 启动后端（默认监听 `http://localhost:8000`）：
```bash
cd memory_app/backend
pip install -r requirements.txt
python main.py
```

2. 启动前端（默认监听 `http://localhost:3000`）：
```bash
cd memory_app/frontend
npm install
npm run dev
```
