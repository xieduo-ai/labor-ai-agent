"""解除情形 → 金额计算场景 的闭集分类器。

为什么单独成模块：compensation.py 已经实现了 9 个解除/终止场景
（illegal / negotiate / incompetent / objective / layoff / medical /
 probation_fail / serious_violation / maternity），但 case_analysis 过去
只把 severance 焦点固定接到 negotiate，导致「不能胜任」「经济性裁员」
「严重违纪」等情形的计算器成了死代码。

这里用关键词闭集把用户陈述的解除理由映射到具体场景，纯确定性、不调模型。
分类结果只用于两件事：
  1. 给 severance 焦点选对 calc_scenario（让金额标签/公式/代通知金口径正确）；
  2. 当理由属于「合法解除且无补偿」（第 39 条）时，抑制 illegal_termination
     焦点，避免策略层把 2N 当成主方案误导用户。

注意：这不是法律结论，只是「按用户陈述的理由选择计算口径」。是否真的合法
仍取决于单位能否举证——这一点在金额备注和结论里会明确提示。
"""
from __future__ import annotations

# 顺序敏感：先匹配更具体的无补偿/特定情形，再匹配一般 N 类情形；
# 都不命中时回落到 negotiate（协商/到期等一般 N 情形）。
TERMINATION_SCENARIO_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("probation_fail", ("不符合录用条件", "试用不合格", "试用期被证明不符合", "试用期不符合")),
    (
        "serious_violation",
        (
            "严重违纪", "严重违反", "严重失职", "营私舞弊",
            "被依法追究刑事责任", "追究刑事责任", "被判刑",
        ),
    ),
    ("incompetent", ("不能胜任", "不胜任", "经培训", "调岗后仍不能", "仍不能胜任")),
    ("objective", ("客观情况", "情势变更", "重大变化", "客观经济情况")),
    ("layoff", ("经济性裁员", "裁减人员", "裁员", "重整", "经营发生严重困难")),
)

# 合法解除且无需经济补偿（《劳动合同法》第 39 条）——这两类理由出现时，
# 违法解除(2N)焦点不应作为可主张主方案。
NO_COMPENSATION_SCENARIOS = frozenset({"probation_fail", "serious_violation"})

# 场景 → 解除类型事实的表述。仅用于把用户已陈述的理由落成 termination_type
# 事实（标 DERIVED），避免出现「已判定为不能胜任解除、却又追问解除类型」的矛盾。
# 不含 negotiate 兜底：理由没命中任何关键词时不能替用户认定解除类型。
SCENARIO_TYPE_LABELS: dict[str, str] = {
    "probation_fail": "试用期被证明不符合录用条件（第39条第1项）",
    "serious_violation": "严重违反规章制度等（第39条）",
    "incompetent": "不能胜任工作，经培训或调岗仍不能胜任（第40条第2项）",
    "objective": "客观情况发生重大变化（第40条第3项）",
    "layoff": "经济性裁员（第41条）",
}


def classify_termination(reason: str | None, *, default: str = "negotiate") -> str:
    """把解除理由文本映射到 compensation 场景名；未命中返回 default。"""
    text = str(reason or "")
    for scenario, keywords in TERMINATION_SCENARIO_RULES:
        if any(kw in text for kw in keywords):
            return scenario
    return default


def termination_type_label(reason: str | None) -> str | None:
    """把已陈述的解除理由落成解除类型事实；未命中具体情形时返回 None（不认定）。"""
    text = str(reason or "")
    for scenario, keywords in TERMINATION_SCENARIO_RULES:
        if any(kw in text for kw in keywords):
            return SCENARIO_TYPE_LABELS.get(scenario)
    return None


def is_legal_no_compensation(reason: str | None) -> bool:
    """理由是否属于第 39 条合法解除（无经济补偿）情形。"""
    return classify_termination(reason) in NO_COMPENSATION_SCENARIOS


def all_scenarios() -> list[str]:
    """分类器可能产出的全部场景（含兜底），用于测试断言闭集。"""
    return [s for s, _ in TERMINATION_SCENARIO_RULES] + ["negotiate"]
