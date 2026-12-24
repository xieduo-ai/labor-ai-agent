"""多源事实融合的 SSE 流：供 main.py 的 /api/fuse/stream 使用。

事件序列（前端按 event 字段分发渲染）：
  start         -> {"total", "files", "transcripts"}                      本次共几路
  source_start  -> {"index","total","kind","label","timepoint"}          哪一路开始处理
  source_retry  -> {"index","label","attempt","reason"}                  识别失败，正在重试一次
  source_done   -> {"index","label","chars","slots","ms"}                该路完成
  source_error  -> {"index","label","message","degraded":true}           单路失败，其余来源继续
  dedupe        -> {"kept","dropped":[{"label","same_as"}]}              视频帧文本重复，已合并
  facts         -> {"table":{...}}                                       事实表（含来源与冲突）
  conflict      -> {"slot","label","candidates":[...],"values":[...]}    逐个冲突单独推送
  done          -> {"summary","degraded","ms"}
  error         -> {"message"}

语音不在这里转写：前端先调既有 /api/transcribe，再把文本作为 transcripts 传进来，
这样 ASR 仍只维护一份实现，融合层不碰音频。
"""
import json
import time
from typing import Iterator

import config
from src import fusion


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def stream_fuse(
    files: list[tuple[str, bytes]],
    meta: list[dict],
    transcripts: list[dict],
    statement: str = "",
) -> Iterator[str]:
    """按「图片/视频帧 → 语音转写文本 → 手工陈述」顺序逐路处理。"""
    has_statement = bool((statement or "").strip())
    total = len(files) + len(transcripts) + (1 if has_statement else 0)

    if total == 0:
        yield _sse("error", {"message": "没有可处理的材料：请至少上传一张图片/一段视频，或输入语音/文本陈述"})
        return

    if not config.LLM_API_KEY or not config.LLM_VL_MODEL:
        # 没有视觉配置时仍能处理语音与文本，不直接终止
        if files:
            yield _sse("error", {"message": "未配置视觉模型，图片与视频帧无法识别；语音与文本仍可用"})
            files = []

    yield _sse("start", {"total": total, "files": len(files), "transcripts": len(transcripts)})

    sources: list[dict] = []
    degraded = False
    index = 0
    t_all = time.time()

    for i, (name, raw) in enumerate(files):
        m = meta[i] if i < len(meta) else {}
        index += 1
        kind = m.get("kind") or "image"
        label = m.get("label") or name or f"材料 {i + 1}"
        timepoint = m.get("timepoint")

        yield _sse("source_start", {
            "index": index, "total": total, "kind": kind,
            "label": label, "timepoint": timepoint,
        })

        t0 = time.time()
        text, err = "", None
        # 抽帧/识别失败重试一次：read_source_image 内部已带退避，这里只加一次整体重试
        for attempt in (1, 2):
            try:
                text = fusion.read_source_image(raw, retries=1)
                err = None
                break
            except Exception as e:  # noqa: BLE001
                err = e
                if attempt == 1:
                    yield _sse("source_retry", {
                        "index": index, "label": label, "attempt": 2,
                        "reason": f"{type(e).__name__}: {e}",
                    })
                    time.sleep(0.6)

        ms = int((time.time() - t0) * 1000)
        if err is not None:
            degraded = True
            yield _sse("source_error", {
                "index": index, "label": label, "degraded": True,
                "message": f"这一路识别失败，已跳过（其余来源继续）：{err}",
            })
            sources.append({"id": f"src-{index}", "kind": kind, "label": label,
                            "timepoint": timepoint, "text": "", "facts": {}, "ok": False})
            continue

        text = (text or "").strip()
        if not text or text == fusion.NO_TEXT:
            degraded = True
            yield _sse("source_error", {
                "index": index, "label": label, "degraded": True,
                "message": "这一路没有识别到文字，已跳过",
            })
            sources.append({"id": f"src-{index}", "kind": kind, "label": label,
                            "timepoint": timepoint, "text": "", "facts": {}, "ok": False})
            continue

        facts = fusion.extract_facts(text)
        yield _sse("source_done", {
            "index": index, "label": label, "chars": len(text),
            "slots": list(facts), "ms": ms,
        })
        sources.append({"id": f"src-{index}", "kind": kind, "label": label,
                        "timepoint": timepoint, "text": text, "facts": facts, "ok": True})

    for t in transcripts:
        text = str(t.get("text") or "").strip()
        index += 1
        label = t.get("label") or "语音转写"
        if not text:
            degraded = True
            yield _sse("source_error", {
                "index": index, "label": label, "degraded": True,
                "message": "语音没有识别出文字，已跳过",
            })
            sources.append({"id": f"src-{index}", "kind": "audio", "label": label,
                            "timepoint": t.get("timepoint"), "text": "", "facts": {}, "ok": False})
            continue

        yield _sse("source_start", {
            "index": index, "total": total, "kind": "audio",
            "label": label, "timepoint": t.get("timepoint"),
        })
        facts = fusion.extract_facts(text)
        yield _sse("source_done", {
            "index": index, "label": label, "chars": len(text),
            "slots": list(facts), "ms": 0,
        })
        sources.append({"id": f"src-{index}", "kind": "audio", "label": label,
                        "timepoint": t.get("timepoint"), "text": text,
                        "facts": facts, "ok": True})

    if has_statement:
        index += 1
        label = "文本陈述"
        yield _sse("source_start", {
            "index": index, "total": total, "kind": "text", "label": label, "timepoint": None,
        })
        facts = fusion.extract_facts(statement)
        yield _sse("source_done", {
            "index": index, "label": label, "chars": len(statement.strip()),
            "slots": list(facts), "ms": 0,
        })
        sources.append({"id": f"src-{index}", "kind": "text", "label": label,
                        "timepoint": None, "text": statement, "facts": facts, "ok": True})

    before = len([s for s in sources if s.get("ok", True)])
    sources = fusion.dedupe_sources(sources)
    after = len([s for s in sources if s.get("ok", True)])
    if before != after:
        yield _sse("dedupe", {
            "kept": after,
            "dropped": [
                {"label": s["label"], "same_as": s.get("same_as")}
                for s in sources if s.get("dropped")
            ],
        })

    table = fusion.merge_facts(sources)
    yield _sse("facts", {"table": table})
    for c in table["conflicts"]:
        yield _sse("conflict", c)

    yield _sse("done", {
        "summary": table["summary"],
        "degraded": degraded,
        "ms": int((time.time() - t_all) * 1000),
    })
