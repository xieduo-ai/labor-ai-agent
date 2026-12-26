"""FastAPI 唯一后端入口：Streamlit 版（app.py）之外的 HTTP 服务，给 Next.js 前端调用。

本地开发：
    uvicorn main:app --reload --port 8000
生产（Railway 等，容器见 Dockerfile）：
    uvicorn main:app --host 0.0.0.0 --port $PORT

接口一览：
    GET  /api/health       探活
    POST /api/qa           法规问答（带多轮历史，JSON）
    POST /api/calc         经济补偿/赔偿金计算（规则见 src/compensation.py）
    POST /api/review       合同文件上传（txt/pdf/图片），按内容自动路由，SSE 流式
    POST /api/review_image 合同照片 / 扫描版 PDF（多模态识别后审查），SSE 流式
    POST /api/review_text  合同正文粘贴（JSON），SSE 流式审查
    POST /api/agent/stream Agent 工具循环（SSE：工具调用过程 + 逐字回答）
    POST /api/agent/run    Agent 非流式版本（脚本调用用）
    POST /api/transcribe   语音录音转文字（服务端 ASR，返回 JSON）
    POST /api/fuse/stream  多源事实融合（图片/视频帧 + 语音文本 + 陈述，SSE 流式）
    POST /api/fuse/resolve 冲突确认后写回事实表（JSON）
    POST /api/replay/save  保存一次分析的事件流（只存事件与结论，不存原始合同文本）
    GET  /api/replay/runs  回放列表；/api/replay/runs/{run_id} 单次回放事件流
    POST /api/cases/analyze 案件分析并落库（带 case_id 续办）
    GET  /api/cases        案件列表；/{case_id} 详情；/versions 版本
    GET  /api/cases/{case_id}/strategy 主张组合 + 风险评分 + 可主张区间（只读）
    POST /api/cases/{case_id}/rollback/{version} 版本回滚
    POST /api/cases/{case_id}/evidence  更新证据状态并重算
    POST /api/cases/{case_id}/documents 生成证据清单/仲裁申请书/被迫解除通知/催告函
"""
import io
import json
import os
from pathlib import Path

import requests

# 本地 .env 优先，云上用平台注入的环境变量
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

# 必须放在 load_dotenv() 之后：config.py 在模块导入时就读取 os.getenv，
# 提前导入会导致本地 .env 里的密钥读不到（线上由平台注入则不受影响）
import config

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from api.agent import router as agent_router
from api.cases import router as cases_router
from api.model_proxy import router as model_proxy_router
from api.fuse_stream import stream_fuse
from api.review_stream import stream_review, stream_vision_review
from api.replay import router as replay_router
from api.search_viz import router as search_viz_router
from src import fusion
from src.case_index import search_cases
from src.compensation import calc_compensation
from src.qa import answer
from src.domain_guard import classify, out_of_domain_reply

app = FastAPI(title="用工合规 AI Agent API", version="2.3.0")
app.include_router(agent_router)
app.include_router(cases_router)
app.include_router(search_viz_router)
app.include_router(replay_router)
app.include_router(model_proxy_router)

# 前端与后端分属两个域名（如 Railway 上两个服务），比赛期间先放开，上线后收紧到具体域名
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- 请求/响应模型 ----------

class QARequest(BaseModel):
    question: str
    history: list[dict] = []  # [{"role":"user","content":"..."}, ...]


class QASource(BaseModel):
    law_name: str
    article_no: str
    text: str = ""
    match_reason: str = ""


class QAResponse(BaseModel):
    answer: str
    sources: list[QASource]
    in_domain: bool = True
    topic: str = ""
    notice: str = ""
    # 类案（独立索引检索，见 src/case_index.py）：标题/要旨/来源等级/可回溯 URL
    cases: list[dict] = []
    # 引用核验与安全闸审计：字段名与 /api/agent/stream 的 done 事件一致，
    # 前端（EvidenceBar）读同一套字段即可，不需要为快问答单独写一套渲染。
    # generation_audit 会如实标注 suppression="none"（非流式没有生成期抑制）。
    citation_audit: dict | None = None
    unverified_articles: list[str] = []
    guard_audit: dict | None = None
    generation_audit: dict | None = None


class ReviewTextRequest(BaseModel):
    text: str


class CalcRequest(BaseModel):
    monthly_wage: float = 0.0
    work_years: float = 0.0
    scenario: str = "illegal"
    local_avg_wage: float | None = None
    # 专项索赔类可选参数
    advance_notice: bool = False
    unsigned_months: float = 11.0
    leave_days: float = 0.0
    hrs_normal: float = 0.0
    hrs_rest: float = 0.0
    hrs_legal: float = 0.0
    injury_grade: int = 10
    # 试用期 / 欠薪 / 竞业 / 服务期 / 押金 / 最低工资
    contract_months: float = 0.0
    unfixed_term: bool = False
    probation_months: float = 0.0
    probation_served_months: float | None = None
    regular_wage: float | None = None
    unpaid_amount: float = 0.0
    unpaid_months: float = 0.0
    non_compete_months: float = 1.0
    local_min_wage: float = 0.0
    training_cost: float = 0.0
    service_months: float = 0.0
    service_remaining_months: float = 0.0
    deposit_amount: float = 0.0
    min_wage_months: float = 1.0


# ---------- 工具 ----------

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff")


def _is_image(filename: str) -> bool:
    return filename.lower().endswith(IMAGE_EXTS)


def _decode_upload(raw: bytes, filename: str) -> str:
    """上传文件 -> 纯文本。txt 按常见中文编码尝试，PDF 用 pdfplumber 抽取。

    扫描版 PDF 没有文字层，pdfplumber 返回空串，由调用方回退到视觉识别。
    """
    if filename.lower().endswith(".pdf"):
        try:
            import pdfplumber
        except ImportError:
            raise HTTPException(status_code=500, detail="PDF 解析未安装（pdfplumber）")
        try:
            with pdfplumber.open(io.BytesIO(raw)) as pdf:
                return "\n".join((p.extract_text() or "") for p in pdf.pages)
        except Exception:  # 损坏/加密 PDF 不直接 500，交给视觉通道再试一次
            return ""

    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise HTTPException(status_code=400, detail="无法识别文件编码（支持 utf-8 / gb18030）")


# ---------- 接口 ----------

@app.get("/api/health")
def health():
    return {"status": "ok", "service": "labor-ai-agent", "version": app.version}


@app.post("/api/qa", response_model=QAResponse)
def qa(req: QARequest):
    """劳动法问答（支持多轮历史）。领域前置判定与 /api/agent/stream 一致：
    越界直接短路返回固定边界说明，不检索法条、不调模型、不生成类案。"""
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="问题不能为空")
    verdict = classify(req.question)
    if not verdict.in_domain:
        return QAResponse(
            answer=out_of_domain_reply(verdict),
            sources=[],
            in_domain=False,
            topic=verdict.topic,
            notice=verdict.notice,
        )
    result = answer(req.question, history=req.history)
    try:
        cases = search_cases(req.question, top_k=2)
    except Exception as e:  # noqa: BLE001  类案失败不影响法条问答
        print(f"[qa] 类案检索失败：{e}")
        cases = []
    return QAResponse(
        answer=result["answer"],
        sources=[QASource(**{k: h.get(k, "") for k in ("law_name", "article_no", "text", "match_reason")})
                 for h in result["sources"]],
        in_domain=True,
        cases=cases,
        citation_audit=result.get("citation_audit"),
        unverified_articles=result.get("unverified_articles") or [],
        guard_audit=result.get("guard_audit"),
        generation_audit=result.get("generation_audit"),
    )


@app.post("/api/calc")
def calc(req: CalcRequest):
    """经济补偿/赔偿金计算。

    规则唯一实现放在 src/compensation.py，前端计算器页和 Agent 的
    calc_compensation 工具都走这里，避免同一套法条口径写两遍。
    """
    try:
        return calc_compensation(
            monthly_wage=req.monthly_wage,
            work_years=req.work_years,
            scenario=req.scenario,
            local_avg_wage=req.local_avg_wage,
            advance_notice=req.advance_notice,
            unsigned_months=req.unsigned_months,
            leave_days=req.leave_days,
            hrs_normal=req.hrs_normal,
            hrs_rest=req.hrs_rest,
            hrs_legal=req.hrs_legal,
            injury_grade=req.injury_grade,
            contract_months=req.contract_months,
            unfixed_term=req.unfixed_term,
            probation_months=req.probation_months,
            probation_served_months=req.probation_served_months,
            regular_wage=req.regular_wage,
            unpaid_amount=req.unpaid_amount,
            unpaid_months=req.unpaid_months,
            non_compete_months=req.non_compete_months,
            local_min_wage=req.local_min_wage,
            training_cost=req.training_cost,
            service_months=req.service_months,
            service_remaining_months=req.service_remaining_months,
            deposit_amount=req.deposit_amount,
            min_wage_months=req.min_wage_months,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/review")
async def review(file: UploadFile = File(...)):
    """上传合同文件（txt/pdf/图片），SSE 流式返回逐条审查结果。

    统一入口，按文件内容路由三条路径：
      txt / 有文字层的 PDF -> 直接抽文字进审查管线
      扫描版 PDF（文字层为空）-> 回退到视觉识别
      图片（手机拍照）-> 视觉识别
    这样前端只用一个上传框，用户不用关心自己传的是哪种。
    """
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="文件为空")
    name = file.filename or ""

    if _is_image(name):
        return StreamingResponse(stream_vision_review(raw, name), media_type="text/event-stream")

    text = _decode_upload(raw, name)
    if len(text.strip()) < 30:
        # 扫描件：pdfplumber 抽不到字，走视觉通道（多一个 extract 事件回显原文）
        if name.lower().endswith(".pdf"):
            return StreamingResponse(
                stream_vision_review(raw, name), media_type="text/event-stream"
            )
        raise HTTPException(status_code=400, detail="合同内容太短，无法审查")
    return StreamingResponse(stream_review(text), media_type="text/event-stream")


@app.post("/api/review_text")
async def review_text(req: ReviewTextRequest):
    """粘贴合同正文（JSON），SSE 流式返回逐条审查结果。"""
    if len(req.text.strip()) < 30:
        raise HTTPException(status_code=400, detail="合同内容太短，无法审查")
    return StreamingResponse(stream_review(req.text), media_type="text/event-stream")


MAX_UPLOAD = 10 * 1024 * 1024  # 10MB，手机拍照一般 2-5MB

@app.post("/api/review_image")
async def review_image(file: UploadFile = File(...)):
    """合同照片 / 扫描版 PDF：先识别文字，再逐条流式审查。

    事件序列比 /api/review 多两个：extract_start（开始识别）、extract（识别出的原文）。
    """
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="文件超过 10MB，请压缩后再上传")
    return StreamingResponse(
        stream_vision_review(raw, file.filename or "upload.jpg"),
        media_type="text/event-stream",
    )


# 语音输入上限：15 秒 16kHz 单声道 WAV 约 0.5MB，留足余量
MAX_AUDIO = 10 * 1024 * 1024


@app.post("/api/transcribe")
async def transcribe(file: UploadFile = File(...)):
    """语音录音转文字：转发到硅基流动 ASR，返回 {"text": "..."}。

    为什么不直接用浏览器 SpeechRecognition：Chrome / Edge 的实现依赖 Google 在线
    识别服务，国内网络稳定返回 network 错误，功能等于不可用。改为前端 Web Audio
    直接采 PCM 编 WAV、这里转发到同厂商的 SenseVoiceSmall；识别文本回显到
    输入框供用户核对后才进入既有 RAG / Agent 管线，和图片识别一样是
    「转文本 → 复用已评测管线」，不引入新的不可核验环节。

    隐私：音频只转发、不落盘、不存储、不写日志。
    """
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="录音为空")
    if len(raw) > MAX_AUDIO:
        raise HTTPException(status_code=413, detail="录音超过 10MB，请说短一点")

    key = config.LLM_API_KEY or config.EMBED_API_KEY
    if not key:
        raise HTTPException(status_code=503, detail="语音识别未配置")

    url = config.LLM_BASE_URL.rstrip("/") + "/audio/transcriptions"
    try:
        r = requests.post(
            url,
            headers={"Authorization": f"Bearer {key}"},
            files={
                "file": (
                    file.filename or "audio.wav",
                    raw,
                    file.content_type or "audio/wav",
                )
            },
            data={"model": config.ASR_MODEL},
            timeout=60,
        )
    except requests.RequestException as e:
        raise HTTPException(status_code=502, detail=f"语音服务连接失败：{type(e).__name__}")

    if r.status_code != 200:
        raise HTTPException(status_code=502, detail=f"语音识别失败（{r.status_code}）")
    try:
        text = (r.json() or {}).get("text", "").strip()
    except ValueError:
        raise HTTPException(status_code=502, detail="语音识别返回格式异常")
    return {"text": text}


# 多源融合：一次最多 6 路材料（一段视频抽 3-5 帧，再加 1-2 张照片）
MAX_FUSE_FILES = 6


class FuseResolveRequest(BaseModel):
    table: dict
    decisions: dict[str, str] = {}


def _json_list(raw: str, field: str) -> list[dict]:
    try:
        data = json.loads(raw or "[]")
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{field} 不是合法 JSON")
    if not isinstance(data, list):
        raise HTTPException(status_code=400, detail=f"{field} 必须是数组")
    return [d for d in data if isinstance(d, dict)]


@app.post("/api/fuse/stream")
async def fuse_stream(
    files: list[UploadFile] = File(default=[]),
    meta: str = Form("[]"),
    transcripts: str = Form("[]"),
    statement: str = Form(""),
):
    """多源事实融合：图片/视频帧 + 语音转写文本 + 手工陈述 → 一张事实表。

    语音不在这里转写，前端先调 /api/transcribe 再以 transcripts 传入，
    保证 ASR 只有一份实现。逐路进度、冲突与降级都通过 SSE 事件下发。
    """
    if len(files) > MAX_FUSE_FILES:
        raise HTTPException(
            status_code=413, detail=f"一次最多 {MAX_FUSE_FILES} 路图片/帧，请合并后再传"
        )

    payload: list[tuple[str, bytes]] = []
    for f in files:
        raw = await f.read()
        if not raw:
            continue
        if len(raw) > MAX_UPLOAD:
            raise HTTPException(
                status_code=413, detail=f"{f.filename or '图片'} 超过 10MB，请压缩后再上传"
            )
        payload.append((f.filename or "material.jpg", raw))

    return StreamingResponse(
        stream_fuse(
            payload,
            _json_list(meta, "meta"),
            _json_list(transcripts, "transcripts"),
            statement,
        ),
        media_type="text/event-stream",
    )


@app.post("/api/fuse/resolve")
def fuse_resolve(req: FuseResolveRequest):
    """用户在冲突卡片上点选后写回事实表。

    只接受该槽位真实存在的来源 id，写回规则在 src/fusion.resolve_facts，
    与前端无关，便于离线测试。
    """
    if not isinstance(req.table.get("slots"), list):
        raise HTTPException(status_code=400, detail="事实表结构不正确")
    return fusion.resolve_facts(req.table, req.decisions)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
