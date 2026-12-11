# Zeabur 部署指南

目标：把本项目从 Railway 迁到 Zeabur，**单端口同源**部署（前端 + 后端 + API 一个 URL）。

---

## 一、为什么选 Zeabur

| 对比项 | Railway | Zeabur |
|---|---|---|
| 国内访问速度 | 慢（海外） | **快**（有国内节点） |
| 免费额度 | 已过期 | **有免费额度** |
| Docker 部署 | 支持 | 支持 |
| 环境变量 | 控制台配置 | 控制台配置 |

---

## 二、项目侧已经做了什么

- **multi-stage Dockerfile**（本仓库根目录）：容器内自动 `npm build` 前端 + 跑 Python 后端
- **`serve_all.py`**：单进程同时托管 `/api/*` 与前端静态页（同源，无 CORS）
- **`.dockerignore`**：排除 `node_modules` / `.next` / `.env`，但保留 `frontend` 源码

**结论：你不需要改任何代码。**

---

## 三、Zeabur 控制台操作步骤

### Step 1：连接仓库

1. 打开 [zeabur.com](https://zeabur.com) → 用 GitHub 登录
2. **New Project** → **Deploy from GitHub**
3. 选 `xieduo-ai/labor-ai-agent` 仓库
4. Zeabur 自动检测到根目录 `Dockerfile` → 用 multi-stage build

### Step 2：配置环境变量

进入刚创建的服务 → **Variables** 标签，添加以下键值（从你本地 `.env` 复制真实值）：

| 变量名 | 值 |
|---|---|
| `LLM_API_KEY` | `sk-xxx`（硅基流动） |
| `LLM_BASE_URL` | `https://api.siliconflow.cn/v1` |
| `LLM_MODEL` | `deepseek-ai/DeepSeek-V3` |
| `LLM_VL_MODEL` | `Qwen/Qwen3-VL-30B-A3B-Instruct` |
| `AGENT_MODEL` | `deepseek-ai/DeepSeek-V3.1` |
| `EMBED_API_KEY` | 同上硅基流动 key |
| `EMBED_BASE_URL` | `https://api.siliconflow.cn/v1` |
| `EMBED_MODEL` | `BAAI/bge-m3` |
| `RERANK_MODEL` | `BAAI/bge-reranker-v2-m3` |
| `USE_RERANK` | `1` |
| `USE_QUERY_REWRITE` | `1` |
| `MIN_RELEVANCE` | `0.25` |
| `CASE_DB_PATH` | `/tmp/demo.sqlite3` |

**不需要设 `PORT`**——Zeabur 会自动注入。

### Step 3：Deploy

- 首次构建约 **5-10 分钟**（要装 npm + Python 依赖 + Next.js 静态导出）
- 失败的话看 **Logs** 标签排查

### Step 4：分配域名

- 进入服务 → **Settings → Domains** → **Generate Domain**
- 形如 `labor-ai-agent.zeabur.app`
- 自动 HTTPS

---

## 四、上线后验证清单

打开分配的域名，逐项确认：

| 页面 | URL | 期望 |
|---|---|---|
| 首页 | `/` | Hero 区双面板（劳动者 / 企业 HR） |
| 劳动者助手 | `/agent/` | 能流式问答（调 DeepSeek） |
| 审合同 | `/review/` | 能上传合同照片（调 Qwen-VL） |
| 赔偿计算器 | `/worker/calculator/` | 能算金额（走 `calc_compensation`） |
| 三结论对照 | `/compare/` | 三种解除理由金额实时翻转 |
| 端侧 AI | `/edge-ai/` | 浏览器本地跑分类模型（首次下载 40MB） |

**关键**：问答、审查、计算器三处都要返回真实数据，不是 mock。

---

## 五、故障排查

### 构建失败

| 报错 | 原因 | 处理 |
|---|---|---|
| `npm ci` 卡住 | Zeabur 拉 npm 慢 | 重试一次 |
| `pip install` 编译错 | 缺 `build-essential` | Dockerfile 已装 |
| `serve_all:app` 报「缺少静态产物」 | Stage 1 产物路径不对 | 检查 `COPY --from=frontend /fe/out/ ./static/` |

### 运行时失败

| 现象 | 原因 | 处理 |
|---|---|---|
| 首页 404 | 静态产物没挂载 | 确认 `static/` 目录存在 |
| `/api/*` 全 500 | 环境变量没配对 | 检查 `LLM_API_KEY` |
| 问答返回「服务暂不可用」 | 硅基流动限流 | 看 Zeabur Logs |
| SSE 断流 | 平台代理切断 | Zeabur 一般支持长流式，如失败联系客服 |

---

## 六、成本

- 免费额度：**1 个 web 服务**（够答辩用）
- 后续商业化：升级到 Pro（约 $5/月）
- LLM 费用另算（硅基流动，答辩演示约 ¥5-10）

---

## 七、回滚

Zeabur 支持一键回滚到上一个版本。出问题时：
- **Deployments** 标签 → 选上一次成功的构建 → **Rollback**
