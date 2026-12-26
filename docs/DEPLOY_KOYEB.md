# Koyeb 部署指南

目标：把本项目部署到 Koyeb 免费层，**单端口同源**（前端 + 后端 + API 一个 URL），供答辩演示用（预计使用到 2026-01-04）。

---

## 一、为什么选 Koyeb（已核对的事实）

| 项目 | Koyeb 免费层 | 说明 |
|---|---|---|
| 常驻实例 | 1 个 web 服务 | 512MB / 0.1 vCPU / 2GB SSD |
| 冷启动 | **1-5 秒** | 空闲 1 小时 scale-to-zero，唤醒很快 |
| 国内访问 | 实测 ~200ms | 节点在法兰克福，答辩现场可接受 |
| 信用卡/实名 | **都不要** | GitHub 登录即可 |
| 费用 | **永久免费** | 25 天用完自动废弃 |
| Docker 部署 | ✅ 连 GitHub 自动构建 | 直接用仓库根目录 Dockerfile |

---

## 二、项目侧已就绪（零代码改动）

- **multi-stage Dockerfile**（仓库根目录）：容器内自动 `npm build` 前端 + 跑 Python 后端
- **`serve_all.py`**：单进程同时托管 `/api/*` 与前端静态页（同源，无 CORS）
- **`.dockerignore`**：排除 `node_modules` / `.next` / `.env`，保留 `frontend` 源码

**你不需要改任何代码。**

---

## 三、Koyeb 控制台操作步骤

### Step 1：注册

1. 打开 [koyeb.com](https://www.koyeb.com)
2. 点 **Get started** → **Sign up with GitHub**
3. 授权 GitHub（只要求 public repo 权限）
4. 不需要绑信用卡，不需要实名

### Step 2：创建服务

1. 控制台 → **Create Service**
2. 选 **GitHub** 来源
3. 仓库选 `xieduo-ai/labor-ai-agent`
4. 分支选 `main`
5. Builder 选 **Dockerfile**（自动检测到根目录 Dockerfile）

### Step 3：配置环境变量

进入刚创建的服务 → **Environment variables**，逐条添加（从本地 `.env` 复制真实值）：

| 变量名 | 值 | 备注 |
|---|---|---|
| `LLM_API_KEY` | `sk-xxx` | 硅基流动 |
| `LLM_BASE_URL` | `https://api.siliconflow.cn/v1` | |
| `LLM_MODEL` | `deepseek-ai/DeepSeek-V3` | |
| `LLM_VL_MODEL` | `Qwen/Qwen3-VL-30B-A3B-Instruct` | |
| `AGENT_MODEL` | `deepseek-ai/DeepSeek-V3.1` | **不要改成 V3** |
| `EMBED_API_KEY` | 同 `LLM_API_KEY` | 硅基流动共用一个 key |
| `EMBED_BASE_URL` | `https://api.siliconflow.cn/v1` | |
| `EMBED_MODEL` | `BAAI/bge-m3` | |
| `RERANK_MODEL` | `BAAI/bge-reranker-v2-m3` | |
| `USE_RERANK` | `1` | |
| `USE_QUERY_REWRITE` | `1` | |
| `MIN_RELEVANCE` | `0.25` | |
| `CASE_DB_PATH` | `/tmp/demo.sqlite3` | 容器内可写路径 |

**不要设 `PORT`**——Koyeb 会自动注入并调你的启动命令。

### Step 4：配置端口

- **Port** 填 `8000`
- **Health check path** 填 `/`（根路径返回首页 HTML）

### Step 5：Deploy

- 首次构建约 **5-10 分钟**（要装 npm + Python 依赖 + Next.js 静态导出）
- 失败的话看 **Logs** 标签排查

### Step 6：分配域名

- 部署成功后，Koyeb 自动分配域名，形如：
  `https://labor-ai-agent-<随机>.koyeb.app`
- 自动 HTTPS，无需手动配证书

---

## 四、上线后验证清单

打开分配的域名，逐项确认：

| 页面 | URL 路径 | 期望 |
|---|---|---|
| 首页 | `/` | Hero 区双面板（劳动者 / 企业 HR） |
| 劳动者助手 | `/agent/` | 能流式问答（调 DeepSeek） |
| 审合同 | `/review/` | 能上传合同照片（调 Qwen-VL） |
| 赔偿计算器 | `/worker/calculator/` | 能算金额（走 `calc_compensation`） |
| 三结论对照 | `/compare/` | 三种解除理由金额实时翻转 |
| 端侧 AI | `/edge-ai/` | 浏览器本地跑中文语义向量模型（首次约 27MB，经 `/api/model-proxy` 同源下载，之后走浏览器缓存） |

**关键**：问答、审查、计算器三处都要返回真实数据，不是 mock。

---

## 五、答辩当天的「预热」流程（重要）

Koyeb 空闲 1 小时后会 scale-to-zero，冷启动 1-5 秒。为避免评委第一次打开时白屏：

1. **答辩前一晚**：自己打开公网链接一次，随便问个问题，确认能跑
2. **答辩当天提前 30 分钟**：再打开一次链接，让服务保持热状态
3. **答辩现场**：直接打开，应该是秒开

如果评委要自己打开链接，告诉他们「第一次加载需要 3-5 秒冷启动，之后就快了」——这是免费层的正常现象。

---

## 六、故障排查

### 构建失败

| 报错 | 原因 | 处理 |
|---|---|---|
| `npm ci` 卡住 | Koyeb 拉 npm 慢 | 重试一次 |
| `pip install` 编译错 | 缺 `build-essential` | Dockerfile 已装 |
| `serve_all:app` 报「缺少静态产物」 | Stage 1 产物路径不对 | 检查 `COPY --from=frontend /fe/out/ ./static/` |
| 512MB 内存不够 | Next.js build 内存爆炸 | 看 Logs，可能要 swap |

### 运行时失败

| 现象 | 原因 | 处理 |
|---|---|---|
| 首页 404 | 静态产物没挂载 | 确认 `static/` 目录存在 |
| `/api/*` 全 500 | 环境变量没配对 | 检查 `LLM_API_KEY` |
| 问答返回「服务暂不可用」 | 硅基流动限流 | 看 Koyeb Logs |
| SSE 断流 | 平台代理切断 | Koyeb 一般支持长流式，如失败联系客服 |
| 内存溢出 OOM | 512MB 太小 | 关闭 `USE_RERANK` 试试 |

---

## 七、1 月 4 日之后

- 不用手动注销
- 免费层到期/长期不用会自动停
- 代码在 GitHub 上永久保留，随时可以重新部署

---

## 八、成本总结

| 项 | 费用 |
|---|---|
| Koyeb 免费层 | **0 元** |
| 硅基流动 API | 答辩演示约 ¥5-10（正常 key 已有余额） |
| **合计** | **≈10 元** |
