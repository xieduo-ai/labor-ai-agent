"""SSE 流式合同审查：供 main.py 的 /api/review（文件上传）与 /api/review_text（正文粘贴）共用。

事件序列（前端按 event 字段分发渲染）：
  meta            -> {"clauses": N, "clause_index": [{seq,label,text}]}  条款总数与原文索引
  clause          -> {"index", "total", "items": [...]}                  每审完一条推送
  facts           -> {"facts": {...}}                                    合同要素核对表
  revision_start  -> {"clauses": N, "note": "..."}                       开始生成修订版合同
  revision        -> {"ok", "items": [...], "skipped", "note"}           逐条修订稿
  done            -> {"summary": {...}}                                  汇总指标
  error           -> {"message": "...", "index": N?}                     单条失败不中断整体

汇总口径与 src/review.review_contract 保持一致（本地复制，不动已验证的评测代码）。
"""
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Iterator

import config
from src.contract_facts import extract_contract_facts
from src.review import _clause_label, review_clause, split_clauses
from src.revision import revise_clauses

# 单轮处理上限，与 src/review.review_contract 的行为一致
MAX_CLAUSES = 40


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def stream_review(text: str) -> Iterator[str]:
    """把合同全文逐条审查，产出 SSE 事件流。"""
    try:
        config.sanity_check()
    except Exception as e:  # 密钥缺失等启动级错误
        yield _sse("error", {"message": f"配置检查失败：{e}"})
        return

    clauses = split_clauses(text)[:MAX_CLAUSES]
    if not clauses:
        yield _sse("error", {"message": "未识别到有效条款：请确认文本为合同条款格式（第X条 / 一、 / 1.）"})
        return

    # 合同期限是试用期上限等判断的前置条件，逐条审查时作为背景注入
    contract_ctx = next(
        (c for c in clauses if "合同期限" in c or c.lstrip().startswith("第一条")), ""
    )
    labels = [_clause_label(c, i) for i, c in enumerate(clauses, 1)]

    # 原文索引先发给前端：左侧「原文条款」栏在审查开始前就能铺出来，
    # 后续每条结果按 seq 挂到对应条款上，未审/失败的条款也不会从列表里消失。
    yield _sse("meta", {
        "clauses": len(clauses),
        "clause_index": [
            {"seq": i, "label": labels[i - 1], "text": c}
            for i, c in enumerate(clauses, 1)
        ],
    })

    all_items = []
    failed = 0
    # 需要修订的条款：只收集有高风险/中风险/低风险的条款，交给修订模块改写
    risky_entries = []
    for i, clause in enumerate(clauses, 1):
        try:
            res = review_clause(clause, contract_ctx=contract_ctx, contract_text=text)
            base = {
                "clause": clause,
                "clause_label": labels[i - 1],
                "sources": res["sources"],
            }
            if res["issues"]:
                new = [{**base, **it} for it in res["issues"]]
                risky_entries.append({
                    "seq": i,
                    "label": labels[i - 1],
                    "clause": clause,
                    "issues": res["issues"],
                })
            else:
                new = [{**base, "risk_level": "无", "risk_type": "其他",
                        "issue": "未发现明显风险", "legal_basis": [],
                        "insufficient_basis": False, "suggestion": "",
                        "consequence": "—"}]
            all_items.extend(new)
            yield _sse("clause", {"index": i, "total": len(clauses), "items": new})
        except Exception as e:  # 单条失败不拖垮整份审查
            failed += 1
            yield _sse("error", {"message": f"第 {i} 条审查失败：{e}", "index": i})

    if risky_entries:
        yield _sse("revision_start", {
            "clauses": len(risky_entries),
            "note": "正在生成修订版合同…",
        })

    # 要素抽取与修订生成互不依赖，并行跑；都不影响已经推送的审查结果。
    facts, revision = None, None
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        facts_future = pool.submit(extract_contract_facts, text)
        revision_future = (
            pool.submit(revise_clauses, risky_entries) if risky_entries else None
        )
        try:
            facts = facts_future.result(timeout=180)
        except Exception as e:  # noqa: BLE001  要素抽取降级，不阻断修订与汇总
            facts = {
                "fields": [], "checks": [], "extract_ok": False,
                "note": f"要素抽取失败：{e}",
                "summary": {"total": 0, "found": 0, "verified": 0,
                            "missing": 0, "high": 0, "mid": 0, "low": 0},
            }
        yield _sse("facts", {"facts": facts})
        if revision_future is not None:
            try:
                revision = revision_future.result(timeout=180)
            except Exception as e:  # noqa: BLE001
                revision = {"ok": False, "items": [], "skipped": 0,
                            "note": f"修订版生成失败：{e}"}
            yield _sse("revision", revision)
    finally:
        # 客户端中途断开时不要卡在等待线程结束上；两个任务都是纯计算，不落盘
        pool.shutdown(wait=False, cancel_futures=True)

    # 汇总口径与 src/review.review_contract 一致。
    # 注意：没有任何引用时，有效率必须为 None 而不是 1.0——否则「零引用」会被显示成
    # 「100% 引用有效」，比直接报错更误导。
    cited = [b for r in all_items for b in r["legal_basis"]]
    exists_n = sum(bool(b.get("exists")) for b in cited)
    matched_n = sum(bool(b.get("quote_ok")) for b in cited if b.get("exists"))
    summary = {
        "clauses": len(clauses),
        "failed": failed,
        "issues": sum(r["risk_level"] in ("高", "中", "低") for r in all_items),
        "high": sum(r["risk_level"] == "高" for r in all_items),
        "mid": sum(r["risk_level"] == "中" for r in all_items),
        "low": sum(r["risk_level"] == "低" for r in all_items),
        "insufficient_basis": sum(bool(r.get("insufficient_basis")) for r in all_items),
        "citation_valid_rate": (exists_n / len(cited)) if cited else None,
        "quote_match_rate": (matched_n / exists_n) if exists_n else None,
    }
    yield _sse("done", {"summary": summary})


def stream_vision_review(raw: bytes, filename: str) -> Iterator[str]:
    """多模态入口：先识别图片/扫描件，再把识别结果交给同一条审查管线。

    事件序列在 stream_review 的基础上多两个：
      extract_start -> {"note": "..."}                     开始识别
      extract       -> {"text", "method", "pages"}        识别完成，前端展示原文供核对
    """
    yield _sse("extract_start", {"note": "正在识别合同文字…"})

    try:
        from src.vision import NOT_CONTRACT, extract_from_upload

        info = extract_from_upload(raw, filename)
    except Exception as e:  # noqa: BLE001  识别失败要明确告知，不能让用户以为审查过了
        yield _sse("error", {"message": f"文字识别失败：{e}"})
        return

    text = (info.get("text") or "").strip()
    if not text or text == NOT_CONTRACT:
        yield _sse("error", {"message": "没有识别到合同条款，请确认拍摄的是合同正文，且文字清晰"})
        return

    yield _sse("extract", {
        "text": text,
        "method": info.get("method", ""),
        "pages": info.get("pages", 0),
        "chars": len(text),
    })
    yield from stream_review(text)
