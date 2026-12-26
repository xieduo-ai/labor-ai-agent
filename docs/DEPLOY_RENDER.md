# Render 部署指南

目标：把「明契 · 用工合规 AI Agent」部署到 Render **免费层**，单端口同源（前端 + 后端 + API 一个 URL），供答辩演示用。

> 背景：Koyeb 并入 Mistral 后已对非付费账号关闭部署入口，2026-12 起改用 Render。
> 本文档与 [DEPLOY_KOYEB.md](./DEPLOY_KOYEB.md) 并列，二者只在控制台操作步骤上有差异，代码侧（Dockerfile、环境变量清单）完全一致。

---

## 一、Render 免费层事实（2026-12 核对）

| 项目 | Render Free | 说明 |
|---|---|---|
| 常驻实例 | 1 个 web 服务 | 512MB 内存 / 0.1 CPU |
| 休眠策略 | **15 分钟无访问自动停** | 下次请求冷启动约 30-60 秒 |
| 月度时长 | 750 小时/月 | 单实例常开够用 |
| 信用卡 | 需要绑定（仅验证，不扣费） | 免费层不产生费用 |
| Docker 部署 | ✅ 直接用仓库根目录 Dockerfile | 无需改代码 |
| 自定义域名 | 自动 HTTPS，域名形如 `mingqi.onrender.com` | |

---

## 二、项目侧已就绪（零代码改动）

- 仓库根目录 `render.yaml`：Blueprint 配置，已包含全部环境变量骨架
- `Dockerfile`：multi-stage 构建，容器内自动 `npm build` 前端 + 跑 Python 后端
- `serve_all.py`：单进程同时托管 `/api/*` 与前端静态页（同源，无 CORS）
- Dockerfile 启动命令已适配 `${PORT:-8000}`，Render 注入的 PORT 能直接接住

**你不需要改任何代码。**

---

## 三、Render 控制台操作步骤

### Step 1：注册并绑定 GitHub

1. 打开 [render.com](https://render.com) → **Get Started**
2. 选 **GitHub** 登录，授权 Render 访问你的仓库
3. 按提示绑定一张信用卡（免费层不会扣费，仅做防滥用验证）

### Step 2：用 Blueprint 导入（推荐）

1. 控制台右上角 **New** → **Blueprint**
2. 选择仓库 `xieduo-ai/labor-ai-agent`，分支 `main`
3. Render 会自动识别根目录 `render.yaml`，服务名显示为 `mingqi`
4. 它会列出所有环境变量，其中标红/需要你填的只有两个：
   - `LLM_API_KEY` → 填硅基流动的 `sk-xxx`
   - `EMBED_API_KEY` → 同上（同一个 key）
5. 其余变量已经在 `render.yaml` 里写好默认值，直接 **Apply**

### Step 3：等首次构建

- 首次构建约 **5-10 分钟**（要装 npm 依赖 + Next.js 静态导出 + pip 依赖）
- 失败的话点服务 → **Logs** 标签看报错

### Step 4：拿到公网域名

- 部署成功后，域名自动生成为：`https://mingqi.onrender.com`
- 自动 HTTPS，无需手动配证书

---

## 四、上线后验证清单

打开 `https://mingqi.onrender.com`，逐项确认：

| 页面 | URL 路径 | 期望 |
|---|---|---|
| 首页 | `/` | Hero 区双面板（劳动者 / 企业 HR） |
| 劳动者助手 | `/agent/` | 能流式问答（调 DeepSeek） |
| 审合同 | `/review/` | 能上传合同照片（调 Qwen-VL） |
| 案件分析 | `/cases/` | 能走闭集规则算金额 |
| 三结论对照 | `/compare/` | 三种解除理由金额实时翻转 |
| 端侧 AI | `/edge-ai/` | 浏览器本地跑中文语义向量模型（首次约 27MB，经 `/api/model-proxy` 同源下载，之后走浏览器缓存） |

**关键**：问答、审查、计算器三处都要返回真实数据，不是 mock。

---

## 五、答辩当天的「预热」流程（重要）

Render 免费层 **15 分钟无访问就休眠**，冷启动 30-60 秒，比 Koyeb 慢。为避免评委第一次打开时白屏：

1. **答辩前一晚**：自己打开公网链接一次，随便问个问题，确认能跑
2. **答辩当天提前 30 分钟**：再打开一次链接，让服务保持热状态
3. **答辩现场**：直接打开，应该是秒开

如果评委要自己打开链接，告诉他们「第一次加载需要 30-60 秒冷启动，之后就快了」——这是免费层的正常现象。

---

## 六、故障排查

### 构建失败

| 报错 | 原因 | 处理 |
|---|---|---|
| `npm ci` 卡住 | 拉 npm 慢 | 点 **Manual Deploy** 重试 |
| `pip install` 编译错 | 缺 `build-essential` | Dockerfile 已装，看 Logs 定位具体包 |
| Next.js build OOM | 512MB 不够 | Logs 里看到 Killed 就是内存爆了，需升级付费实例或本地先 build 好 |
| `render.yaml` 解析失败 | YAML 缩进错 | 检查文件，缩进必须是两空格 |

### 运行时失败

| 现象 | 原因 | 处理 |
|---|---|---|
| 首页 404 | 静态产物没挂载 | 确认 `static/` 目录存在 |
| `/api/*` 全 500 | 环境变量没配对 | 检查 `LLM_API_KEY` / `EMBED_API_KEY` |
| 启动后立即休眠 | 15 分钟无访问 | 正常现象，不是故障 |
| 问答返回「服务暂不可用」 | 硅基流动限流 | 看 Render Logs |
| SSE 断流 | Render 代理超时 | 一般 55 秒内没问题，长流可联系客服 |

---

## 七、成本总结

| 项 | 费用 |
|---|---|
| Render 免费层 | **0 元**（绑卡验证但不扣费） |
| 硅基流动 API | 答辩演示约 ¥5-10（正常 key 已有余额） |
| **合计** | **≈10 元** |
