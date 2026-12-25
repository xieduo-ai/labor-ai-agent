# Multi-stage build：容器内构建前端静态产物，单端口同源托管前后端。
# 用途：Zeabur / Railway / 任何只暴露一个端口的 PaaS 都能跑。
# 启动后：uvicorn serve_all:app 同时提供 /api/* 与 / 静态页面。

# ---- Stage 1: Node 构建 Next.js 静态导出 ----
FROM node:20-slim AS frontend
WORKDIR /fe

# 单独复制清单缓存依赖层，改前端源码不重跑 npm ci
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci

COPY frontend/ ./

# next.config.ts 里 STATIC_EXPORT=1 走 output: "export" 分支
ENV STATIC_EXPORT=1
# 同源部署：静态产物里的请求走相对路径。
# 必须显式给空串——之前没注入时，旧的 API_BASE 写法把 http://localhost:8000
# 烤进了 chunk，线上浏览器请求打向访客本机，全部 Failed to fetch。
# 前端另有运行时兜底（lib/api.ts::resolveApiBase），这里再钉一层构建期常量。
ENV NEXT_PUBLIC_API_BASE=
RUN npm run build
# 产物在 /fe/out/

# ---- Stage 2: Python 后端 ----
FROM python:3.11-slim

WORKDIR /app

# build-essential：某些 Python 依赖（jieba / pydantic-core）需要编译
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 后端代码（.dockerignore 已排除 node_modules / out / 密钥）
COPY . .

# 前端静态产物落到 static/——serve_all.py 优先读这里
COPY --from=frontend /fe/out/ ./static/

# Zeabur / Railway 会注入 $PORT，不能硬编码
# 用 serve_all:app 单进程同源托管；main:app 行为不变，本地开发仍可单独跑
CMD ["sh", "-c", "uvicorn serve_all:app --host 0.0.0.0 --port ${PORT:-8000}"]
