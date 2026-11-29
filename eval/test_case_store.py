"""case_store 的确定性回归测试（不调模型）。

覆盖：新建与版本递增、分析结果落库/读回、续办取回事实、版本快照、
回滚追加新版本、列表摘要与过滤、删除清理历史、空 case_id 报错。

跑法（用项目 conda 环境）：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_case_store.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 必须在导入 case_store 之前指定临时库，避免测试污染 data/cases/
_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CASE_DB_PATH"] = str(Path(_TMP.name) / "cases.sqlite3")

from src import case_store  # noqa: E402
from src.case_analysis import analyze_case  # noqa: E402
from src.case_model import Case, Issue  # noqa: E402

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


def main() -> int:
    print("\n[1] 新建与版本递增")
    c = Case.new(title="违法解除", region="湖北")
    info = case_store.save(c, action="create")
    check(info["version"] == 1 and info["created"] is True, "首次保存为 v1", str(info))
    check(case_store.exists(c.case_id), "保存后案件可查询")

    c.dispute_summary = "无理由辞退"
    info2 = case_store.save(c, action="update")
    check(info2["version"] == 2 and info2["created"] is False, "再次保存递增到 v2", str(info2))
    check(case_store.load(c.case_id).dispute_summary == "无理由辞退", "最新版内容已更新")

    print("\n[2] 分析结果落库与续办")
    r = analyze_case(
        "我在公司干了5年，月薪8000，2025年1月1日被无理由辞退，没有提前通知。",
        facts={
            "employment_start": "2020-01-01", "termination_date": "2025-01-01",
            "monthly_wage": 8000, "work_years": 5, "termination_reason": "无理由辞退",
            "written_notice": False,
        },
        use_llm=False, as_of=date(2025, 1, 10),
    )
    case_store.save(r.case, action="analyze")
    loaded = case_store.load(r.case.case_id)
    check(loaded is not None and len(loaded.issues) == len(r.case.issues), "焦点往返保留")
    check(loaded is not None and loaded.amounts and loaded.amounts[0].result == 80000,
          "金额往返保留 2N=80000")
    flat = {k: f.value for k, f in (loaded.facts if loaded else {}).items()}
    check(flat.get("monthly_wage") == 8000 and flat.get("work_years") == 5,
          "可取回事实用于续办", str(flat.get("monthly_wage")))
    # 读回的日期是 ISO 字符串，续办时应被 analyze_case 重新归一化成 date
    again = analyze_case("补充：公司一直没签书面合同。", facts=flat, use_llm=False,
                         as_of=date(2025, 1, 10))
    check(again.case.facts.get("employment_start") is not None
          and again.case.facts["employment_start"].value == date(2020, 1, 1),
          "读回的事实可直接续办，日期被正确归一化")

    print("\n[3] 版本快照与回滚")
    c2 = Case.new(title="版本回滚")
    case_store.save(c2, action="create")
    c2.add_issue(Issue(issue_id="i1", key="probation", label="试用期违法"))
    case_store.save(c2, action="update")

    vs = case_store.versions(c2.case_id)
    check([v["version"] for v in vs] == [2, 1], "版本列表新的在前", str(vs))
    old = case_store.load_version(c2.case_id, 1)
    check(old is not None and not old.issues, "v1 快照不含后加的焦点")
    check(case_store.load_version(c2.case_id, 99) is None, "不存在的版本返回 None")

    restored = case_store.rollback(c2.case_id, 1)
    check(not restored.issues, "回滚返回 v1 的内容")
    latest = case_store.load(c2.case_id)
    check(latest is not None and not latest.issues, "最新版已回到 v1 内容")
    vs = case_store.versions(c2.case_id)
    check(vs[0]["version"] == 3, "回滚追加新版本 v3", str(vs[0]))
    check(vs[0]["action"] == "rollback_from_v1", "动作标记回滚来源", str(vs[0]))

    try:
        case_store.rollback("case_not_exist", 1)
        check(False, "回滚不存在的案件应报错")
    except KeyError:
        check(True, "回滚不存在的案件报 KeyError")

    print("\n[4] 列表摘要与过滤")
    rows = case_store.list_cases(limit=10)
    check(all("payload" not in row for row in rows), "列表不返回整份 payload")
    check(rows[0]["updated_at"] >= rows[-1]["updated_at"], "按更新时间倒序")
    check(any(row["case_id"] == c2.case_id for row in rows), "能列出已保存案件")
    check(isinstance(rows[0].get("summary"), dict), "summary 已解析为对象")

    q = case_store.list_cases(query="辞退")
    check(len(q) == 1 and q[0]["case_id"] == r.case.case_id, "标题关键词过滤", str(q))
    draft = case_store.list_cases(status="draft")
    check(any(row["case_id"] == c2.case_id for row in draft)
          and all(row["status"] == "draft" for row in draft), "状态过滤只返回同类")

    print("\n[5] 删除与参数校验")
    check(case_store.delete(c.case_id) is True, "删除案件成功")
    check(case_store.load(c.case_id) is None, "删除后读不到")
    check(case_store.versions(c.case_id) == [], "历史版本一并清理")
    check(case_store.delete(c.case_id) is False, "重复删除返回 False")

    try:
        case_store.save(Case(case_id=""))
        check(False, "空 case_id 应报错")
    except ValueError:
        check(True, "空 case_id 报 ValueError")

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
