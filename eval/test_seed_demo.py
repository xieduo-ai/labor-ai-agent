"""演示种子脚本的回归测试（不调模型，不碰真实案件库）。

覆盖：首次写入 5 个演示案件、重复执行按标题跳过、--reset 重建后总数不翻倍、
金额与文书确实生成。

跑法（用项目 conda 环境）：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_seed_demo.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

_TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CASE_DB_PATH"] = str(Path(_TMP.name) / "cases.sqlite3")

from src import case_store  # noqa: E402
import seed_demo_cases  # noqa: E402

_failed = 0


def check(cond: bool, label: str, detail: str = "") -> None:
    global _failed
    if cond:
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}  {detail}")


def main() -> int:
    print("\n[1] 首次写入")
    rows = seed_demo_cases.seed()
    check(len(rows) == 5, "写入 5 个演示案件", str(len(rows)))
    check(all(r.get("case_id") for r in rows), "每个案件都有 case_id")
    check(all(r["title"].startswith(seed_demo_cases.PREFIX) for r in rows), "标题带演示前缀")
    check(sum(1 for r in rows if r.get("amounts")) >= 4, "至少 4 个案件算出金额", str(rows))
    check(any(r.get("documents") for r in rows), "至少 1 个案件附带文书")
    check(len(case_store.list_cases(limit=50)) == 5, "库中恰好 5 个案件")

    print("\n[2] 重复执行按标题跳过")
    again = seed_demo_cases.seed()
    check(all(r.get("skipped") for r in again), "第二次全部跳过")
    check(len(case_store.list_cases(limit=50)) == 5, "案件数没有翻倍")

    print("\n[3] --reset 重建")
    reset = seed_demo_cases.seed(reset=True)
    check(all(not r.get("skipped") for r in reset), "reset 后重新创建")
    titles = [r["title"] for r in case_store.list_cases(limit=50)]
    check(len(titles) == 5 and len(set(titles)) == 5, "标题不重复且总数仍为 5", str(titles))

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
