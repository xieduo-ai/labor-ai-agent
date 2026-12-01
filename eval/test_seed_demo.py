"""演示种子脚本的回归测试（不调模型，不碰真实案件库）。

覆盖：首次写入 7 个演示案件、重复执行按标题跳过、--reset 重建后总数不翻倍、
金额与文书确实生成，并覆盖「合法解除 0 补偿」与「N+1」两种结论。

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
    check(len(rows) == 7, "写入 7 个演示案件", str(len(rows)))
    check(all(r.get("case_id") for r in rows), "每个案件都有 case_id")
    check(all(r["title"].startswith(seed_demo_cases.PREFIX) for r in rows), "标题带演示前缀")
    check(sum(1 for r in rows if r.get("amounts")) >= 6, "至少 6 个案件算出金额", str(rows))
    check(any(r.get("documents") for r in rows), "至少 1 个案件附带文书")
    check(len(case_store.list_cases(limit=50)) == 7, "库中恰好 7 个案件")
    zero_demo = next((r for r in rows if "0 补偿" in r["title"]), None)
    check(zero_demo is not None and any(a["result"] == 0 for a in zero_demo["amounts"]),
          "合法解除演示案件的补偿金额为 0", str(zero_demo))
    n1_demo = next((r for r in rows if "N+1" in r["title"]), None)
    check(n1_demo is not None and any(a["result"] == 48000 for a in n1_demo["amounts"]),
          "不能胜任演示案件算出 N+1=48000", str(n1_demo))

    print("\n[2] 重复执行按标题跳过")
    again = seed_demo_cases.seed()
    check(all(r.get("skipped") for r in again), "第二次全部跳过")
    check(len(case_store.list_cases(limit=50)) == 7, "案件数没有翻倍")

    print("\n[3] --reset 重建")
    reset = seed_demo_cases.seed(reset=True)
    check(all(not r.get("skipped") for r in reset), "reset 后重新创建")
    titles = [r["title"] for r in case_store.list_cases(limit=50)]
    check(len(titles) == 7 and len(set(titles)) == 7, "标题不重复且总数仍为 7", str(titles))

    print(f"\n{'全部通过' if _failed == 0 else f'失败 {_failed} 项'}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
