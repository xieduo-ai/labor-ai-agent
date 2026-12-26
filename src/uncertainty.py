"""不确定性可计算：多路径采样 + 结论要点一致度 + 校准指标。

为什么需要：
  单次贪心生成会给任何问题一个「确定」的语气，哪怕模型自己换个说法就会变。
  这里对同一问题用略高温度采样 N 路（默认 3 路），只取结论要点，
  按要点集合的一致度打分：
    - 一致度 >= 阈值：正常回答（confidence 照常展示）；
    - 一致度介于两阈值之间：回答保留，但标注「建议线下核实」；
    - 一致度低于降级阈值：直接拒答，不给确定结论。
  一致度本身作为 confidence 参与 ECE / 过度自信率 / 拒答准确率校准。

边界：
  - 一致度是**结论要点集合**的 Jaccard 相似度（条号 + 金额 + 结论词），
    是确定性、可离线复算的代理指标；它不是概率校准意义上的后验概率。
  - 采样只取「结论要点」，不取分析过程，避免长文本让所有样本看起来都不一致。
"""
from __future__ import annotations

import re

from src.output_guard import article_key

_ARTICLE_RE = re.compile(r"第[一二三四五六七八九十百零〇两\d]+条")
_AMOUNT_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(万元|万|元)")

# 结论方向词：只取「会不会 / 能不能 / 支不支持」这类会改变当事人行动的判断。
# 同一方向的正反表述都收进来，样本之间用集合差异体现分歧。
_CONCEPTS: dict[str, re.Pattern] = {
    "可以主张": re.compile(
        r"(?<!不)(?:可以|可)(?:要求|主张|获得|拿到)|有权(?:要求|主张)|能(?:要求|主张|获得|拿到)"
    ),
    "不能主张": re.compile(r"不能(?:要求|主张|获得|拿到)|无权(?:要求|主张)|不予支持|不支持"),
    "违法": re.compile(r"违法解除|违法辞退|属于违法"),
    "合法": re.compile(r"合法解除|合法辞退|并不违法|不构成违法"),
    "应支付": re.compile(r"(应当|需要|应)(支付|赔偿|补偿)"),
    "无需支付": re.compile(r"(无需|不需|不用|不必)(支付|赔偿|补偿)"),
    "属于劳动关系": re.compile(r"属于劳动关系|构成劳动关系|存在劳动关系"),
    "不属于劳动关系": re.compile(r"不属于劳动关系|不构成劳动关系|不存在劳动关系"),
    "有效": re.compile(r"条款有效|协议有效|是有效的"),
    "无效": re.compile(r"条款无效|协议无效|是无效的|无效"),
    "应受理": re.compile(r"(应予|应当|会)(受理|支持)"),
    "不受理": re.compile(r"不予受理|不会受理|不属于受理范围"),
    "建议仲裁": re.compile(r"建议.{0,6}(仲裁|起诉)"),
    "建议协商": re.compile(r"建议.{0,6}协商|协商解决"),
}


def extract_points(text: str) -> set[str]:
    """把一段结论要点拆成可比较的集合：条号 + 金额 + 结论方向词。"""
    points: set[str] = set()
    for art in _ARTICLE_RE.findall(text or ""):
        key = article_key(art)
        if key:
            points.add(f"art:{key}")
    for m in _AMOUNT_RE.finditer(text or ""):
        try:
            value = float(m.group(1)) * (10000 if "万" in m.group(2) else 1)
        except ValueError:
            continue
        if value > 0:
            points.add(f"amt:{round(value, 2)}")
    for name, pattern in _CONCEPTS.items():
        if pattern.search(text or ""):
            points.add(f"c:{name}")
    return points


def _jaccard(a: set[str], b: set[str]) -> float:
    union = a | b
    if not union:
        return 1.0
    return len(a & b) / len(union)


def agreement_of(samples: list[str]) -> dict:
    """多路样本的结论要点一致度（两两 Jaccard 的均值）。"""
    texts = [s for s in (samples or []) if str(s).strip()]
    if len(texts) < 2:
        return {
            "agreement": 0.0,
            "paths": len(texts),
            "pairwise": [],
            "points": [],
            "insufficient": True,
        }
    point_sets = [extract_points(t) for t in texts]
    pairwise = []
    for i in range(len(point_sets)):
        for j in range(i + 1, len(point_sets)):
            pairwise.append(round(_jaccard(point_sets[i], point_sets[j]), 4))
    score = sum(pairwise) / len(pairwise) if pairwise else 0.0
    union = set().union(*point_sets)
    return {
        "agreement": round(score, 4),
        "paths": len(texts),
        "pairwise": pairwise,
        "points": sorted(union),
        "insufficient": False,
    }


def decide(score: float, caution: float, refuse: float) -> str:
    """一致度 -> 处置：ok / caution / refuse。"""
    if score < refuse:
        return "refuse"
    if score < caution:
        return "caution"
    return "ok"


def build_sampling_messages(question: str, articles, digests) -> list[dict]:
    """构造采样用的紧凑上下文。

    不把完整工具 JSON 塞回去：采样关心的是「结论要点是否稳定」，
    给它已确认的条号与工具结论摘要就够了，也避免三路采样成本失控。
    """
    allowed = "、".join(sorted({str(a) for a in (articles or ()) if str(a).strip()})) or "（本次未检索到条号）"
    summary = "\n".join(f"- {d}" for d in (digests or []) if d) or "（本次没有工具结果）"
    return [
        {
            "role": "system",
            "content": (
                "你是结论核验器。只依据下面给出的已确认依据回答，不要展开分析、不要复述题干。"
                "用 2~4 行写清：(1) 能否主张/是否成立；(2) 关键金额或计算口径；"
                "(3) 引用的条号（只能从给定条号里选，没有就写「无具体条号」）。"
            ),
        },
        {
            "role": "user",
            "content": f"问题：{question}\n\n已确认条号：{allowed}\n\n工具结论摘要：\n{summary}",
        },
    ]


def caution_notice(info: dict, caution: float) -> str:
    """一致度偏低时追加在回答末尾的提示（不改写正文，只如实标注）。"""
    score = float(info.get("agreement") or 0.0)
    return (
        f"\n\n（多路径复核：{info.get('paths', 0)} 路独立结论要点一致度 {score:.2f}，"
        f"低于 {caution:.2f} 阈值；以上仅为可能方向，具体结论建议线下核实后再主张。）"
    )


def refusal_reply(info: dict, caution: float, refuse: float) -> str:
    """一致度过低时的拒答话术：不把不稳定的推断包装成确定结论。"""
    score = float(info.get("agreement") or 0.0)
    return (
        f"多路径复核未能得到稳定结论：同一问题的 {info.get('paths', 0)} 路独立结论要点"
        f"一致度仅 {score:.2f}（拒答阈值 {refuse:.2f}，提示阈值 {caution:.2f}）。"
        "这说明本次推断受表达方式影响较大，为避免给出确定结论误导你，本次不作确定回答。\n\n"
        "建议：\n"
        "1. 先补充关键事实（所在地区、入职/离职时间、月工资、解除方式、证据情况）；\n"
        "2. 拨打 12333 人力资源社会保障服务热线；\n"
        "3. 向用人单位所在地的劳动人事争议仲裁委员会咨询。"
    )


def calibrate(records: list[dict], bins: int = 5) -> dict:
    """按 confidence 分箱计算 ECE、过度自信率与拒答准确率。

    records 每条字段：
      confidence   一致度（0~1）
      correct      该题结论是否正确（确定性标签）
      should_refuse 该题是否本应降级/拒答
      refused      系统实际是否降级/拒答

    ECE 的口径写死：等宽分箱，|acc(bin) - conf(bin)| 按样本数加权求和。
    """
    valid = [r for r in records if r.get("confidence") is not None]
    n = len(valid)
    if n == 0:
        return {
            "n": 0, "ece": None, "overconfidence_rate": None,
            "refusal_accuracy": None, "bins_detail": [],
        }

    width = 1.0 / max(1, bins)
    buckets: list[list[dict]] = [[] for _ in range(max(1, bins))]
    for r in valid:
        conf = min(0.999999, max(0.0, float(r["confidence"])))
        idx = min(len(buckets) - 1, int(conf / width))
        buckets[idx].append(r)

    ece = 0.0
    detail = []
    for idx, bucket in enumerate(buckets):
        if not bucket:
            continue
        conf_mean = sum(float(r["confidence"]) for r in bucket) / len(bucket)
        acc = sum(1 for r in bucket if r.get("correct")) / len(bucket)
        weight = len(bucket) / n
        ece += weight * abs(acc - conf_mean)
        detail.append({
            "bin": f"{idx * width:.1f}-{(idx + 1) * width:.1f}",
            "n": len(bucket),
            "confidence": round(conf_mean, 4),
            "accuracy": round(acc, 4),
            "gap": round(acc - conf_mean, 4),
        })

    over = [r for r in valid if float(r["confidence"]) >= 0.8 and not r.get("correct")]
    should = [r for r in valid if r.get("should_refuse")]
    not_should = [r for r in valid if not r.get("should_refuse")]
    refused_ok = sum(1 for r in should if r.get("refused"))
    answered_ok = sum(1 for r in not_should if not r.get("refused"))

    return {
        "n": n,
        "ece": round(ece, 4),
        "mean_confidence": round(sum(float(r["confidence"]) for r in valid) / n, 4),
        "accuracy": round(sum(1 for r in valid if r.get("correct")) / n, 4),
        "overconfidence_rate": round(len(over) / n, 4),
        "refusal_accuracy": round((refused_ok + answered_ok) / n, 4),
        "should_refuse": len(should),
        "refused": sum(1 for r in valid if r.get("refused")),
        "missed_refusal_rate": round(1 - refused_ok / len(should), 4) if should else None,
        "false_refusal_rate": round(
            1 - answered_ok / len(not_should), 4
        ) if not_should else None,
        "bins_detail": detail,
    }
