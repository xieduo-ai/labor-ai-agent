"""把一次真实 Agent 分析的事件流存进回放库（本地或线上同一个脚本）。

为什么需要它：回放列表默认是空的，演示时点开「分析回放」看不到任何记录。
这里真实调用一次 /api/agent/stream，把收到的 SSE 事件原样交给 /api/replay/save，
不手工拼事件、不伪造结论。

用法：
    python eval/seed_replay.py                          # 只写本地（http://127.0.0.1:8000）
    python eval/seed_replay.py --base https://<线上域名>  # 写线上容器
    python eval/seed_replay.py --question "试用期最长可以约定多久？"
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

DEFAULT_QUESTION = "我在公司干了3年，月薪8000，昨天突然被辞退，能拿多少赔偿？"


def run_stream(base: str, question: str, timeout: int = 240) -> tuple[list[dict], dict]:
    """跑一次 Agent SSE，返回 (事件列表, done 事件内容)。"""
    events: list[dict] = []
    done: dict = {}
    with requests.post(
        f"{base}/api/agent/stream",
        json={"message": question, "history": []},
        stream=True,
        timeout=timeout,
    ) as resp:
        resp.raise_for_status()
        event_name = ""
        for raw in resp.iter_lines(decode_unicode=False):
            if not raw:
                continue
            line = raw.decode("utf-8", "replace")
            if line.startswith("event: "):
                event_name = line[7:].strip()
                continue
            if not line.startswith("data: "):
                continue
            try:
                data = json.loads(line[6:])
            except json.JSONDecodeError:
                continue
            ev = {"event": event_name}
            ev.update(data if isinstance(data, dict) else {"value": data})
            events.append(ev)
            if event_name == "done":
                done = ev
    return events, done


def save(base: str, label: str, events: list[dict], done: dict) -> dict:
    summary = {
        "tools_used": done.get("tools_used"),
        "rounds": done.get("rounds"),
        "citation_audit": done.get("citation_audit"),
        "plan_audit": done.get("plan_audit"),
        "fact_blocks": done.get("fact_blocks"),
        "guard_audit": done.get("guard_audit"),
    }
    r = requests.post(
        f"{base}/api/replay/save",
        json={"kind": "agent", "label": label, "events": events, "summary": summary},
        timeout=60,
    )
    r.raise_for_status()
    return r.json()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--question", default=DEFAULT_QUESTION)
    args = ap.parse_args()

    base = args.base.rstrip("/")
    print(f"→ {base} 真实跑一次 Agent（可能需要 10–90 秒）…")
    started = time.time()
    events, done = run_stream(base, args.question)
    print(f"   收到 {len(events)} 个事件，耗时 {int(time.time() - started)}s")
    if not events:
        print("失败：没有收到任何事件")
        return 1
    if not done:
        print("失败：没收到 done 事件（回答未完成）")
        return 1

    saved = save(base, args.question, events, done)
    print(f"   已保存：{saved}")

    runs = requests.get(f"{base}/api/replay/runs", timeout=30).json().get("runs", [])
    print(f"   回放列表现有 {len(runs)} 条：")
    for r in runs[:5]:
        print(f"   - {r['id']} | {r['kind']} | {r['event_count']} 事件 | {r['created_at']} | {r['label'][:40]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
