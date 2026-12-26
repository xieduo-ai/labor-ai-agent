"""不确定性可计算的离线契约测试（不调模型、不联网）。

覆盖：
  1. 结论要点抽取：汉字/阿拉伯条号、4.8 万 / 48000 元 归一；
  2. 多路一致度：相同=1、完全相反=0、部分重合按 Jaccard；
  3. 处置阈值：ok / caution / refuse 的边界；
  4. 校准指标：ECE、过度自信率、拒答准确率的口径可复算；
  5. 采样上下文只含「已确认条号 + 工具摘要」，不塞完整工具 JSON。

用法：
    E:\\Anaconda\\envs\\laborai\\python.exe eval\\test_uncertainty.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.uncertainty import (  # noqa: E402
    agreement_of,
    build_sampling_messages,
    calibrate,
    caution_notice,
    decide,
    extract_points,
    refusal_reply,
)

PASS = 0
FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [PASS] {name}{f'：{detail}' if detail else ''}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}{f'：{detail}' if detail else ''}")


def test_points() -> None:
    print("\n[1] 结论要点抽取与归一")
    a = extract_points("依据《劳动合同法》第八十七条，可以主张赔偿金 4.8 万元。")
    b = extract_points("根据第87条，有权要求赔偿 48000 元。")
    check("条号归一后相同", "art:87" in a and "art:87" in b, str(a))
    check("金额归一后相同", "amt:48000.0" in a and "amt:48000.0" in b, str(b))
    check("结论方向词被抽到", "c:可以主张" in a and "c:可以主张" in b, str(a | b))
    check("无效/有效方向可区分", extract_points("该条款无效") != extract_points("该条款有效"))


def test_agreement() -> None:
    print("\n[2] 多路一致度")
    same = [
        "可以主张赔偿金 48000 元，依据第八十七条。",
        "依据第八十七条，可以主张 48000 元赔偿。",
        "可主张 4.8 万元，依据第87条。",
    ]
    r = agreement_of(same)
    check("三路同义 -> 1.0", abs(r["agreement"] - 1.0) < 1e-9, str(r))
    check("配对数为 3", len(r["pairwise"]) == 3, str(r["pairwise"]))

    diff = [
        "可以主张违法解除赔偿金，依据第八十七条。",
        "不能主张赔偿，条款有效，依据第四十七条。",
        "建议协商解决，无需支付补偿。",
    ]
    r2 = agreement_of(diff)
    check("三路分歧 -> 低分", r2["agreement"] < 0.2, str(r2))

    r3 = agreement_of(["只有一路"])
    check("少于两路标记 insufficient", r3["insufficient"] is True, str(r3))


def test_decision() -> None:
    print("\n[3] 处置阈值")
    check("高分 -> ok", decide(0.8, 0.6, 0.34) == "ok")
    check("中分 -> caution", decide(0.45, 0.6, 0.34) == "caution")
    check("低分 -> refuse", decide(0.2, 0.6, 0.34) == "refuse")
    check("边界值向下取严", decide(0.34, 0.6, 0.34) == "caution")


def test_messages() -> None:
    print("\n[4] 采样上下文")
    msgs = build_sampling_messages(
        "公司违法辞退，能赔多少？",
        {"第八十七条", "第四十七条"},
        ["计算赔偿：¥48,000"],
    )
    blob = "\n".join(m["content"] for m in msgs)
    check("包含问题", "公司违法辞退" in blob)
    check("包含闭集条号", "第八十七条" in blob and "第四十七条" in blob)
    check("包含工具摘要", "48,000" in blob)
    check("不包含完整工具 JSON 字段", '"articles"' not in blob and "{'" not in blob)


def test_calibration() -> None:
    print("\n[5] 校准指标口径")
    records = [
        # 2 条高置信且正确，2 条低置信且错误
        {"confidence": 0.9, "correct": True, "should_refuse": False, "refused": False},
        {"confidence": 0.9, "correct": True, "should_refuse": False, "refused": False},
        {"confidence": 0.1, "correct": False, "should_refuse": True, "refused": True},
        {"confidence": 0.1, "correct": False, "should_refuse": True, "refused": True},
    ]
    out = calibrate(records, bins=5)
    check("n=4", out["n"] == 4, str(out["n"]))
    # 分箱：0.0-0.2 与 0.8-1.0 各 2 条，|1-0.9| 与 |0-0.1| 各 0.1，权重各 0.5
    check("ECE=0.1", abs(out["ece"] - 0.1) < 1e-9, str(out["ece"]))
    check("过度自信=0", out["overconfidence_rate"] == 0, str(out["overconfidence_rate"]))
    check("拒答准确=1", out["refusal_accuracy"] == 1.0, str(out["refusal_accuracy"]))

    over = calibrate([
        {"confidence": 0.95, "correct": False, "should_refuse": False, "refused": False},
        {"confidence": 0.2, "correct": True, "should_refuse": False, "refused": False},
    ], bins=5)
    check("高置信错误计入过度自信", over["overconfidence_rate"] == 0.5, str(over))
    check("该答未答 -> 误拒答率 0", over["false_refusal_rate"] == 0.0, str(over))
    miss = calibrate([
        {"confidence": 0.1, "correct": False, "should_refuse": True, "refused": False},
    ], bins=5)
    check("该拒未拒 -> 漏拒答率 1.0", miss["missed_refusal_rate"] == 1.0, str(miss))


def test_texts() -> None:
    print("\n[6] 降级/拒答话术")
    info = {"agreement": 0.45, "paths": 3}
    notice = caution_notice(info, 0.6)
    check("提示含一致度与阈值", "0.45" in notice and "0.60" in notice, notice)
    reply = refusal_reply({"agreement": 0.1, "paths": 3}, 0.6, 0.34)
    check("拒答含一致度与阈值", "0.10" in reply and "0.34" in reply, reply[:80])
    check("拒答给线下核实路径", "12333" in reply and "仲裁" in reply)


def main() -> int:
    print("不确定性离线契约测试")
    test_points()
    test_agreement()
    test_decision()
    test_messages()
    test_calibration()
    test_texts()
    print(f"\n结果：PASS {PASS} / FAIL {FAIL}")
    return 1 if FAIL else 0


def test_offline_suite() -> None:
    """pytest 入口：整套离线契约必须全过（不依赖模型 Key）。"""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
