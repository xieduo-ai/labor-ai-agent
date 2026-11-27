"""《劳动争议司法解释（二）》场景化适用层。

为什么单独做一层
----------------
法释〔2025〕12 号（2025-09-01 施行）21 条里，有一半直接对应合同审查和劳动者高频问题：
转包/挂靠用工责任、关联单位交替用工、未签书面合同二倍工资、连续订立两次固定期限、
合同期满继续用工、竞业限制范围与补偿、放弃社保、违法解除后继续履行、仲裁时效……
这些条文已经在索引里，但「能检索到」不等于「会被用上」：
- 合同审查的 closed-set 候选由检索决定，模型不一定能拿到这几条；
- 问答模型看到条文也未必知道它是最新的裁判口径。

这里把「什么事实 → 哪条新规」写成可测试的规则，供三条链路共用：
1. 检索：命中场景时把对应条文注入候选（带 via 标记），不替换原结果；
2. 合同审查：对竞业限制、放弃社保这类已有明确新规的条款，确定性补引条文；
3. 问答/Agent：来源里出现新规时，提示模型优先采用并注明施行日期。

原则
----
- 只在触发词明确命中时注入，不把新规当万能补丁；
- 条文原文从索引加载，quote 逐字截取，不手写法条；
- 注入是补充，原检索结果与既有排序保持不变。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

NEW_LAW = "最高人民法院关于审理劳动争议案件适用法律问题的解释（二）"
OLD_LAW = "最高人民法院关于审理劳动争议案件适用法律问题的解释（一）"
EFFECTIVE = "2025-09-01"


@dataclass(frozen=True)
class Scenario:
    key: str
    label: str
    articles: tuple[tuple[str, str], ...]
    any_of: tuple[str, ...]
    all_of: tuple[str, ...] = ()
    none_of: tuple[str, ...] = ()
    review: bool = False
    hint: str = ""


# 场景顺序即注入顺序；同一问题命中多个场景时按此顺序取前几个条文。
SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "contractor", "转包/分包用工责任",
        ((NEW_LAW, "第一条"),),
        (r"包工头", r"转包", r"分包", r"实际施工人"),
        none_of=(r"挂靠",),
        hint="承包人把业务转包/分包给不具备合法经营资格的主体，承包人承担用工主体责任。",
    ),
    Scenario(
        "affiliation", "挂靠经营用工责任",
        ((NEW_LAW, "第二条"),),
        (r"挂靠",),
        hint="无资质主体挂靠有资质单位经营，被挂靠单位承担用工主体责任。",
    ),
    Scenario(
        "related_employer", "关联单位交替/同时用工",
        ((NEW_LAW, "第三条"),),
        (r"关联公司", r"关联单位", r"关联企业", r"交替用工", r"混同用工", r"轮流.{0,4}签"),
        hint="关联单位交替或同时用工，可按用工管理行为确认劳动关系，并可请求关联单位共同担责。",
    ),
    Scenario(
        "double_wage", "未签书面合同二倍工资",
        ((NEW_LAW, "第六条"), (NEW_LAW, "第七条")),
        (r"没签合同", r"未签合同", r"没有签合同", r"未订立书面劳动合同", r"二倍工资", r"双倍工资"),
        hint="二倍工资按月计算；不可抗力、劳动者故意或重大过失等情形可免责。",
    ),
    Scenario(
        "auto_renew", "合同期满自动续延",
        ((NEW_LAW, "第八条"),),
        (r"合同期满.{0,10}(怀孕|孕期|产期|哺乳|工伤|医疗期|服务期|工会)",
         r"合同到期.{0,10}(怀孕|孕期|产期|哺乳|工伤|医疗期|服务期|工会)",
         r"期满.{0,8}自动续延", r"不得解除.{0,8}合同期满"),
        hint="合同期满但存在不得解除、服务期未满、工会任期未满等情形，期限自动续延，不属于未签合同。",
    ),
    Scenario(
        "deemed_open_ended", "视为已订立无固定期限",
        ((NEW_LAW, "第九条"),),
        (r"视为.{0,10}无固定期限", r"已订立无固定期限"),
        hint="视为已订立无固定期限后，可要求补订书面合同；但该期间不支持二倍工资。",
    ),
    Scenario(
        "consecutive_contracts", "连续订立二次固定期限",
        ((NEW_LAW, "第十条"),),
        (r"连续.{0,4}(两次|二次)", r"延长.{0,6}合同期限", r"自动续延",
         r"换.{0,6}(公司|单位|主体).{0,6}签"),
        hint="协商延长累计满一年、自动续延、换主体但仍在原岗位等规避行为，可认定为连续订立二次。",
    ),
    Scenario(
        "expiry_continue", "合同期满后继续用工",
        ((NEW_LAW, "第十一条"),),
        (r"合同到期.{0,8}(继续|还在|仍在|上班)", r"期满.{0,8}(继续|还在|仍在|上班)",
         r"没续签", r"未续签"),
        hint="合同期满后继续用工超过一个月且未表示异议，可请求按原条件续订；符合条件可要求无固定期限。",
    ),
    Scenario(
        "service_period", "服务期与特殊待遇",
        ((NEW_LAW, "第十二条"),),
        (r"服务期", r"专项培训", r"安家费", r"特殊待遇"),
        all_of=(r"违约金|赔偿|赔多少|赔钱",),
        hint="服务期+特殊待遇提前离职，赔偿可按实际损失、过错程度、已履行年限综合确定。",
    ),
    Scenario(
        "non_compete_scope", "竞业限制范围过宽",
        ((NEW_LAW, "第十三条"),),
        # 同时命中「竞业类表述」和「地域/行业范围过宽」才注入，避免普通竞业条款被误伤。
        # 期限超二年由劳动合同法第二十四条和模型判断处理，这里不拿「三年」做触发词，
        # 否则合同期限写成「三年」时会被误判成竞业期限过宽。
        (r"(?s)(?=.*(?:竞业|同行业|不得从事.{0,10}(?:同行|同类)))"
         r"(?=.*(?:全国|全球|所有地区|所有行业|任何地区|任何行业|同行业|全行业|整个行业|永久|终身))",),
        review=True,
        hint="竞业范围、地域、期限应与劳动者接触的商业秘密相适应，超出合理比例部分可能无效。",
    ),
    Scenario(
        "non_compete_no_comp", "竞业限制未约定经济补偿",
        ((OLD_LAW, "第三十六条"),),
        (r"竞业", r"同行业", r"不得从事.{0,10}(同行|同类)"),
        none_of=(r"补偿", r"补偿金", r"经济补偿"),
        review=True,
        hint="未约定经济补偿，劳动者履行竞业义务后可主张按离职前十二个月平均工资的30%按月支付。",
    ),
    Scenario(
        "in_service_non_compete", "在职期间竞业限制",
        ((NEW_LAW, "第十四条"),),
        (r"在职期间.{0,8}竞业", r"在职竞业"),
        hint="对高管、高级技术人员等约定在职期间竞业限制，不以未付补偿为由认定无效。",
    ),
    Scenario(
        "non_compete_breach", "违反竞业限制责任",
        ((NEW_LAW, "第十五条"),),
        (r"违反.{0,4}竞业.{0,12}(违约金|返还|补偿)",),
        hint="违反有效竞业限制约定，用人单位可请求返还已付补偿并支付违约金。",
    ),
    Scenario(
        "illegal_termination_continue", "违法解除后继续履行",
        ((NEW_LAW, "第十六条"), (NEW_LAW, "第十八条")),
        (r"继续履行", r"恢复劳动关系", r"回去上班", r"要求.{0,4}回去"),
        hint="违法解除后能否继续履行按六种情形判断；可以继续履行的，应支付解除后至恢复前一日工资。",
    ),
    Scenario(
        "occupational_health", "离岗前职业健康检查",
        ((NEW_LAW, "第十七条"),),
        (r"离岗前.{0,10}职业健康检查", r"职业病.{0,10}离岗", r"离岗.{0,6}体检"),
        hint="未组织离岗前职业健康检查，劳动者解除后可请求继续履行，另有例外情形。",
    ),
    Scenario(
        "social_waiver", "约定放弃社会保险",
        ((NEW_LAW, "第十九条"),),
        (r"放弃.{0,8}(社保|社会保险)", r"不(缴|交|办理|参加).{0,8}(社保|社会保险)",
         r"无需缴纳.{0,4}(社保|社会保险)", r"(社保|社会保险).{0,6}(折现|补贴|随工资发放)"),
        review=True,
        hint="约定或承诺无需缴纳社保无效；劳动者可据此解除并主张经济补偿，补缴后可要求返还已付补偿。",
    ),
    Scenario(
        "arbitration_limit", "仲裁时效抗辩",
        ((NEW_LAW, "第二十条"),),
        (r"时效抗辩", r"仲裁时效", r"一审.{0,6}时效"),
        hint="仲裁期间因自身原因未提时效抗辩，一审、二审再提一般不支持；新证据除外。",
    ),
)


def match_scenarios(text: str) -> list[Scenario]:
    """返回文本命中的场景（按 SCENARIOS 顺序）。"""
    t = text or ""
    out = []
    for s in SCENARIOS:
        if s.any_of and not any(re.search(p, t) for p in s.any_of):
            continue
        if s.all_of and not all(re.search(p, t) for p in s.all_of):
            continue
        if s.none_of and any(re.search(p, t) for p in s.none_of):
            continue
        out.append(s)
    return out


_BY_KEY: dict[tuple[str, str], dict] | None = None


def _chunk(law: str, article: str) -> dict | None:
    global _BY_KEY
    if _BY_KEY is None:
        # 延迟导入，避免 retrieve -> judicial_rules -> retrieve 的循环
        from src.retrieve import _load

        _BY_KEY = {(c["law_name"], c["article_no"]): c for c in _load()["chunks"]}
    return _BY_KEY.get((law, article))


def article_entries(text: str, review_only: bool = False) -> list[tuple[dict, Scenario]]:
    """命中场景对应的条文 chunk（副本）及来源场景，按 key 去重。"""
    out: list[tuple[dict, Scenario]] = []
    seen: set[tuple[str, str]] = set()
    for s in match_scenarios(text):
        if review_only and not s.review:
            continue
        for law, article in s.articles:
            key = (law, article)
            if key in seen:
                continue
            c = _chunk(law, article)
            if not c:
                continue
            seen.add(key)
            out.append((dict(c), s))
    return out


# ---------- 合同审查：确定性补引 ----------

_TEMPLATES: dict[str, dict] = {
    "social_waiver": {
        "risk_level": "高",
        "risk_type": "社保",
        "issue": "约定无需缴纳社会保险，该约定无效",
        "suggestion": "删除放弃社保的约定，依法为乙方缴纳社会保险；已支付的社保补偿，在补缴后可依法主张返还",
        "consequence": "该约定无效；劳动者可据此解除劳动合同并主张经济补偿，企业仍需补缴社保并可能承担滞纳金。",
    },
    "non_compete_scope": {
        "risk_level": "中",
        "risk_type": "竞业限制",
        "issue": "竞业限制范围、地域或期限与劳动者实际接触的商业秘密不相适应",
        "suggestion": "将竞业范围限定为实际接触的商业秘密对应的业务和地域，期限不超过二年，并约定经济补偿",
        "consequence": "超出合理比例的部分可能被认定无效；企业据此主张违约金时，法院只支持合理范围内的约定。",
    },
    "non_compete_no_comp": {
        "risk_level": "中",
        "risk_type": "竞业限制",
        "issue": "竞业限制未约定经济补偿",
        "suggestion": "约定按月支付经济补偿，标准不低于离职前十二个月平均工资的30%，且不低于当地最低工资标准",
        "consequence": "劳动者履行竞业义务后可主张按上述标准支付补偿；企业不能仅以未约定补偿为由免除支付义务。",
    },
}


def _basis_entries(scenario: Scenario) -> list[dict]:
    """从索引里的条文原文构造 closed-set 引用（quote 逐字截取前 80 字）。"""
    out = []
    for law, article in scenario.articles:
        c = _chunk(law, article)
        if not c:
            continue
        out.append({
            "law": law,
            "article": article,
            "quote": (c.get("text") or "")[:80],
            "exists": True,
            # 同上：quote 是原文前缀，逐字校验必然通过
            "quote_ok": True,
        })
    return out


def _find_issue(issues: list[dict], required: tuple[str, ...], any_of: tuple[str, ...]) -> dict | None:
    for it in issues:
        blob = f"{it.get('risk_type', '')} {it.get('issue', '')} {it.get('suggestion', '')}"
        if all(k in blob for k in required) and (not any_of or any(k in blob for k in any_of)):
            return it
    return None


def _merge_basis(target: dict, entries: list[dict]) -> int:
    """把新规引用并入已有 issue，返回实际新增/修复条数。

    模型有时会引用对的条号但摘录改写（quote_ok=False）。此时用索引原文的
    逐字前缀把它替换掉，避免「引用条号正确、摘录却对不上」继续留在结果里。
    """
    basis = target.setdefault("legal_basis", [])
    index = {(b.get("law"), b.get("article")): b for b in basis}
    added = 0
    for e in entries:
        key = (e["law"], e["article"])
        old = index.get(key)
        if old is None:
            basis.append(e)
            index[key] = e
            added += 1
        elif not old.get("exists") or not old.get("quote_ok"):
            old.update(e)
            added += 1
    if basis:
        target["insufficient_basis"] = False
    return added


def _new_issue(key: str, entries: list[dict]) -> dict:
    tpl = _TEMPLATES[key]
    return {
        **tpl,
        "legal_basis": entries,
        "insufficient_basis": False,
        "rule_verified": True,
    }


def _repair_bad_quotes(issues: list[dict], entries: list[dict]) -> int:
    """把任意 issue 上「条号对、摘录错」的新规引用替换成逐字原文前缀。"""
    fixed = 0
    for it in issues:
        for b in it.get("legal_basis") or []:
            for e in entries:
                if (b.get("law"), b.get("article")) != (e["law"], e["article"]):
                    continue
                if not b.get("exists") or not b.get("quote_ok"):
                    b.update(e)
                    fixed += 1
    return fixed


def apply_review_rules(issues: list[dict], clause: str) -> tuple[list[dict], dict]:
    """对单个合同条款补引新规，返回 (issues, audit)。

    只处理有明确新规依据且适合在条款层面判断的场景：
    - 约定放弃社保 -> 第十九条（高风险）
    - 竞业限制范围/期限过宽 -> 第十三条
    - 竞业限制未约定补偿 -> 解释（一）第三十六条
    其余场景属于个案事实判断，交给问答/Agent，不在合同审查里硬报。
    """
    audit = {
        "rule": f"劳动争议司法解释（二）·{EFFECTIVE}施行",
        "applied": False,
        "scenarios": [],
        "articles": [],
    }
    matched = [s for s in match_scenarios(clause or "") if s.review]
    # 先处理「未约定补偿」再处理「范围过宽」，避免后者的建议文案被前者误当成同一个问题合并
    order = {"social_waiver": 0, "non_compete_no_comp": 1, "non_compete_scope": 2}
    matched.sort(key=lambda s: order.get(s.key, 9))

    for s in matched:
        entries = _basis_entries(s)
        if not entries:
            continue
        audit["scenarios"].append(s.label)
        audit["articles"].extend(f"{e['law']}{e['article']}" for e in entries)

        if s.key == "social_waiver":
            target = _find_issue(issues, (), ("社保", "社会保险"))
        elif s.key == "non_compete_no_comp":
            target = _find_issue(issues, ("竞业",), ("补偿", "补偿金", "经济补偿"))
        else:  # non_compete_scope
            target = _find_issue(
                issues, ("竞业",), ("范围", "地域", "区域", "全国", "合理", "比例", "行业")
            )

        if target is not None:
            if _merge_basis(target, entries):
                audit["applied"] = True
            if s.key == "social_waiver" and target.get("risk_level") != "高":
                target["risk_level"] = "高"
                target["rule_verified"] = True
                audit["applied"] = True
            if s.key.startswith("non_compete") and target.get("risk_level") in ("低", "未知"):
                target["risk_level"] = "中"
                target["rule_verified"] = True
                audit["applied"] = True
        elif s.key in _TEMPLATES:
            issues.append(_new_issue(s.key, entries))
            audit["applied"] = True

        if _repair_bad_quotes(issues, entries):
            audit["applied"] = True

    audit["scenarios"] = list(dict.fromkeys(audit["scenarios"]))
    audit["articles"] = list(dict.fromkeys(audit["articles"]))
    return issues, audit
