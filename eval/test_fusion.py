# -*- coding: utf-8 -*-
"""多源融合的离线测试：mock 视觉与语音返回，不调模型、不联网。

覆盖：槽位抽取、多源一致、真冲突、金额/日期容差、帧去重、
用户确认写回、SSE 逐路进度与单路失败降级。

运行：conda run -n laborai python eval/test_fusion.py
"""
import io
import json
import os
import sys
from contextlib import redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from src import fusion  # noqa: E402

# 离线测试不依赖真实密钥：视觉通道会被 mock 掉，这里只满足「已配置」判断
config.LLM_API_KEY = config.LLM_API_KEY or "test-key"
config.LLM_VL_MODEL = config.LLM_VL_MODEL or "test-vl"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}{'' if cond else '：' + str(detail)}")


def slot(table, key):
    return next((s for s in table["slots"] if s["key"] == key), None)


# ---------- 1. 抽取 ----------

def test_extract():
    print("\n[1] 单源抽取")
    f = fusion.extract_facts(
        "我2022年3月1日入职武汉一家公司，月薪8000元，日薪约360元，"
        "2024年6月被违法辞退，拖欠工资6500元，延时加班20小时"
    )
    check("月薪抽到 8000", f.get("monthly_wage", {}).get("value") == 8000, f.get("monthly_wage"))
    check("日薪抽到 360", f.get("daily_wage", {}).get("value") == 360, f.get("daily_wage"))
    check("入职日期抽到", f.get("start_date", {}).get("value") == "2022年3月1日", f.get("start_date"))
    check("解除日期抽到", f.get("separation_date", {}).get("value") == "2024年6月", f.get("separation_date"))
    check("欠付金额抽到 6500", f.get("arrears_amount", {}).get("value") == 6500, f.get("arrears_amount"))
    check("延时加班 20 小时", f.get("hrs_normal", {}).get("value") == 20, f.get("hrs_normal"))
    check("自述身份判为劳动者", f.get("party_role", {}).get("value") == "劳动者", f.get("party_role"))

    # 「拖欠工资 2 个月」是时长不是金额，不能当欠款
    f2 = fusion.extract_facts("公司拖欠工资2个月了")
    check("时长不误判为欠款", "arrears_amount" not in f2, f2.get("arrears_amount"))

    # 合同正文甲乙双方同时出现时不判定当事人角色
    f3 = fusion.extract_facts("甲方（用人单位）：某公司  乙方（劳动者）：张某")
    check("合同双方不误判角色", "party_role" not in f3, f3.get("party_role"))

    f4 = fusion.extract_facts("我是公司HR，负责处理员工离职")
    check("自述用人单位", f4.get("party_role", {}).get("value") == "用人单位", f4.get("party_role"))


# ---------- 2. 一致 / 冲突 ----------

def _src(sid, kind, label, text, timepoint=None):
    return {"id": sid, "kind": kind, "label": label, "timepoint": timepoint,
            "text": text, "facts": fusion.extract_facts(text), "ok": True}


def test_merge():
    print("\n[2] 多源归并与冲突判定")
    # 经典冲突：语音说 8000，工资条显示 6500
    sources = [
        _src("src-1", "image", "工资条.jpg", "2024年5月 应发工资 6500 元 实发 5980 元"),
        _src("src-2", "audio", "语音转写", "我月薪是8000元"),
    ]
    table = fusion.merge_facts(sources)
    wage = slot(table, "monthly_wage")
    check("月薪判为冲突", wage["status"] == "conflict", wage["status"])
    check("冲突时不静默取值", wage["value"] is None, wage["value"])
    check("冲突候选含两个来源", len(wage["candidates"]) == 2, wage["candidates"])
    check("冲突含两条原话", all(c["quote"] for c in wage["candidates"]), wage["candidates"])
    check("conflicts 列表有 1 项", len(table["conflicts"]) == 1, table["conflicts"])
    check("冲突值展示两种", len(table["conflicts"][0]["values"]) == 2, table["conflicts"][0]["values"])

    # 用户点选工资条（src-1）
    res = fusion.resolve_facts(table, {"monthly_wage": "src-1"})
    wage = slot(res["table"], "monthly_wage")
    check("确认后写回 6500", wage["value"] == 6500, wage["value"])
    check("状态变为 resolved", wage["status"] == "resolved", wage["status"])
    check("被否决的来源仍可追溯", len(wage.get("rejected", [])) == 1, wage.get("rejected"))
    check("conflicts 已清空", res["table"]["conflicts"] == [], res["table"]["conflicts"])
    check("applied 记录槽位", res["applied"] == ["monthly_wage"], res["applied"])

    # 传错来源 id 不能改值
    bad = fusion.resolve_facts(fusion.merge_facts(sources), {"monthly_wage": "src-99"})
    check("非法来源被拒绝", bad["applied"] == [] and bad["rejected"], bad)

    # 多源一致
    agree = fusion.merge_facts([
        _src("src-1", "image", "工资条.jpg", "月薪 8000 元"),
        _src("src-2", "audio", "语音转写", "我月薪8000元"),
    ])
    w = slot(agree, "monthly_wage")
    check("两源一致判 agreed", w["status"] == "agreed", w["status"])
    check("一致时给出值", w["value"] == 8000, w["value"])


def test_tolerance():
    print("\n[3] 容差")
    check("8000 vs 8000.4 不算冲突", fusion.same_value("monthly_wage", 8000, 8000.4))
    check("8000 vs 7800 算冲突", not fusion.same_value("monthly_wage", 8000, 7800))
    check("同年同月不同日算冲突",
          not fusion.same_value("start_date", "2023年5月1日", "2023年5月8日"))
    check("只到月的日期不算冲突",
          fusion.same_value("start_date", "2023年5月", "2023年5月1日"))
    check("跨月算冲突",
          not fusion.same_value("separation_date", "2024年6月", "2024年7月"))
    check("加班 20 vs 20.4 小时不算冲突", fusion.same_value("hrs_normal", 20, 20.4))


def test_dedupe():
    print("\n[4] 视频帧去重")
    same = "劳动合同  甲方：某公司 乙方：张某 第一条 合同期限三年"
    sources = [
        _src("src-1", "frame", "第 1 秒画面", same, 1),
        _src("src-2", "frame", "第 4 秒画面", same + " ", 4),
        _src("src-3", "frame", "第 7 秒画面", "工资条 2024年5月 应发6500元", 7),
        _src("src-4", "image", "考勤表.jpg", same, None),
    ]
    kept = fusion.dedupe_sources(sources)
    check("重复帧被丢弃 1 个",
          len([s for s in kept if s.get("dropped")]) == 1,
          [s["label"] for s in kept if s.get("dropped")])
    check("保留先出现的那一帧", kept[0]["ok"] is True, kept[0]["ok"])
    check("不同内容的帧保留", kept[2]["ok"] is True, kept[2])
    check("跨模态不参与去重", kept[3]["ok"] is True, kept[3])


# ---------- 5. SSE 进度与降级 ----------

def _sse_events(gen):
    out = []
    for frame in gen:
        name = frame.split("event: ", 1)[1].split("\n", 1)[0]
        data = json.loads(frame.split("data: ", 1)[1].strip())
        out.append((name, data))
    return out


def test_stream():
    print("\n[5] SSE 逐路进度与单路失败降级")
    from api.fuse_stream import stream_fuse

    calls = {"n": 0}
    original = fusion.read_source_image

    def fake(raw, retries=2):
        calls["n"] += 1
        if raw == b"BAD":
            raise RuntimeError("视觉模型调用失败：超时")
        if raw == b"BADONCE":
            if calls["n"] == 2:  # 第一次调用失败，重试成功
                return "月薪 9000 元"
            raise RuntimeError("首次失败")
        return raw.decode()

    fusion.read_source_image = fake
    try:
        events = _sse_events(stream_fuse(
            [("统一.jpg", "月薪 6500 元".encode()), ("坏帧.jpg", b"BAD"),
             ("重试帧.jpg", b"BADONCE")],
            [{"label": "工资条.jpg", "kind": "image"},
             {"label": "第 3 秒画面", "kind": "frame", "timepoint": 3},
             {"label": "第 6 秒画面", "kind": "frame", "timepoint": 6}],
            [{"label": "语音转写", "kind": "audio", "text": "我月薪是8000元"}],
            "我2022年3月1日入职",
        ))
    finally:
        fusion.read_source_image = original

    names = [e[0] for e in events]
    check("有 start 事件", names[0] == "start", names[:3])
    check("total = 4 路（3 图 + 1 语音）+1 陈述 = 5",
          events[0][1]["total"] == 5, events[0][1])
    check("每路都有 source_start",
          names.count("source_start") == 5, names)
    check("失败的一路有 source_error", "source_error" in names, names)
    check("失败后重试一次", "source_retry" in names, names)
    check("重试成功的那一路有 source_done",
          len([e for e in events if e[0] == "source_done"]) == 3,
          [e[1]["label"] for e in events if e[0] == "source_done"])
    check("有 facts 事件", "facts" in names, names)
    check("done 标记 degraded", events[-1][0] == "done" and events[-1][1]["degraded"] is True,
          events[-1])

    table = next(e[1]["table"] for e in events if e[0] == "facts")
    check("失败的一路不计入来源数", table["summary"]["sources"] == 3, table["summary"])
    wage = slot(table, "monthly_wage")
    check("重试成功的帧参与融合", wage["status"] == "conflict", wage and wage["status"])

    # 空输入要给出明确错误
    empty = _sse_events(stream_fuse([], [], [], ""))
    check("空材料返回 error", empty[0][0] == "error", empty)


def main():
    print("=" * 60)
    print("多源融合离线测试（视觉/语音全部 mock，不调模型）")
    print("=" * 60)
    test_extract()
    test_merge()
    test_tolerance()
    test_dedupe()
    test_stream()
    print("\n" + "=" * 60)
    print(f"结果：通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：" + "；".join(FAIL))
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
