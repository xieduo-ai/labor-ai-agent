"""Agent 运行审计：只记录可核验的元数据，不落原始对话与合同正文。

为什么只记元数据：项目对外的承诺是「合同与录音不落盘、不存储」。审计日志如果
把用户原话、合同全文写进去，等于自己拆掉这个承诺。所以这里只记长度、哈希、
工具序列、核验结果这类可以公开给评委看的运行指标，既能证明「每次结论都可追溯」，
又不碰隐私。

写盘失败一律吞掉：审计是旁路，不能因为它把主流程带崩。
"""
import hashlib
import json
from datetime import datetime

import config


def text_hash(text: str) -> str:
    """只留前 12 位，够区分不同请求，又不可逆。"""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:12]


def log_run(record: dict) -> None:
    try:
        config.AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        line = {"ts": datetime.now().isoformat(timespec="seconds"), **record}
        with open(config.AUDIT_DIR / "agent_runs.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001  审计是旁路，失败不影响主流程
        pass


def recent(limit: int = 20) -> list[dict]:
    """最近 N 条审计记录，新的在前。文件损坏的行直接跳过。"""
    path = config.AUDIT_DIR / "agent_runs.jsonl"
    if not path.exists():
        return []
    rows = []
    for ln in path.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            continue
    return list(reversed(rows))
