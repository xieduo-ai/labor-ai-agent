"""把一个复合问题拆成多个检索意图。

为什么不让模型来拆：拆分是确定性的字符串匹配问题，规则可枚举、可测试、
零延迟，不会因为模型抽风漏掉一个争议点。真正需要模型的是「怎么回答」，
而不是「要不要分别查试用期和二倍工资」。

只在命中 ≥2 个意图时才拆分；单一意图仍用原句检索（保留口语扩展的效果，
也避免多余的网络往返）。
"""
from dataclasses import dataclass, field

# (key, 展示名, 触发词, 该意图的检索用语)
# 检索用语刻意写成法条里的说法，让 BM25 和向量都更容易命中。
INTENTS = [
    ("probation", "试用期", ("试用期", "试用"), "试用期 期限 上限 违法约定 赔偿金"),
    ("double_wage", "未签合同二倍工资",
     ("没签合同", "未签合同", "没有签合同", "二倍工资", "双倍工资", "书面劳动合同"),
     "未订立书面劳动合同 二倍工资 起算 支付"),
    ("overtime", "加班费", ("加班", "加班费", "超时工作", "996"),
     "延长工作时间 休息日 法定节假日 加班费 计算标准"),
    ("annual_leave", "年休假", ("年假", "年休假", "未休"),
     "年休假 天数 未休 工资报酬 三倍"),
    ("termination", "解除与赔偿",
     ("辞退", "开除", "解除", "裁员", "被裁", "走人", "离职", "违法解除", "赔偿金", "经济补偿"),
     "违法解除 裁员 经济性裁员 裁减人员 经济补偿 赔偿金 计算"),
    ("wage", "工资拖欠", ("欠薪", "拖欠", "克扣", "不发工资", "降薪", "欠工资"),
     "拖欠 克扣 劳动报酬 支付 加付赔偿金"),
    ("social", "社会保险", ("社保", "社会保险", "五险", "断缴", "补缴"),
     "社会保险 缴纳 补缴 用人单位责任"),
    ("non_compete", "竞业限制", ("竞业", "竞业限制"),
     "竞业限制 适用人员 补偿 违约金 效力"),
    ("injury", "工伤", ("工伤", "受伤", "职业病"),
     "工伤认定 工伤保险待遇 伤残等级"),
    ("maternity", "女职工三期", ("产假", "怀孕", "孕期", "生育", "哺乳", "三期"),
     "女职工 孕期 产期 哺乳期 产假 解除限制"),
    ("relation", "用工关系认定",
     ("外包", "挂靠", "平台", "骑手", "主播", "劳务派遣", "承揽", "个体工商户"),
     "劳动关系认定 挂靠经营 用工主体责任 劳务派遣"),
    ("arbitration", "仲裁诉讼", ("仲裁", "起诉", "诉讼", "时效", "管辖"),
     "劳动争议 仲裁 时效 管辖 举证"),
]


@dataclass
class QueryPlan:
    """一次检索的意图规划：单一意图时 queries 就是原问题。"""
    intents: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    multi: bool = False


def decompose(question: str) -> QueryPlan:
    q = (question or "").strip()
    if not q:
        return QueryPlan([], [q], False)

    hits = []
    for _key, label, keywords, sub_query in INTENTS:
        matched = [k for k in keywords if k in q]
        if matched:
            # 把用户原词拼进子查询，避免「裁员」被泛化成「违法解除」后丢掉主题
            hits.append((min(q.find(k) for k in matched), label, f"{matched[0]} {sub_query}"))

    # 按争议点在问题里出现的先后排序，最多取 3 个，避免候选池膨胀
    hits.sort(key=lambda x: x[0])
    hits = hits[:3]

    if len(hits) <= 1:
        return QueryPlan([h[1] for h in hits], [q], False)
    return QueryPlan([h[1] for h in hits], [h[2] for h in hits], True)


if __name__ == "__main__":
    for q in [
        "试用期约定了一年，现在还没签合同，我能要二倍工资吗",
        "违法辞退我，而且三年没休年假，能赔多少",
        "公司没签合同要赔我多少",
    ]:
        p = decompose(q)
        print(f"\nQ: {q}\n  intents={p.intents} multi={p.multi}\n  queries={p.queries}")
