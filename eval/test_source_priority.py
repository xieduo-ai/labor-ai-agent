"""来源优先级 / 同条互斥的离线测试，不调模型、不读索引。

运行：python eval/test_source_priority.py
"""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import src.source_priority as sp

BASE = "用人单位违反本法规定解除或者终止劳动合同的，应当依照本法规定的经济补偿标准的二倍向劳动者支付赔偿金。"


def item(law, art, text, score=1.0):
    return {"law_name": law, "article_no": art, "text": text, "score": score}


def main():
    with patch.object(sp.config, "USE_SOURCE_DEDUPE", True), patch.object(sp.config, "DEDUPE_SIM", 0.75):
        same_tier = [
            item("中华人民共和国劳动合同法", "第三十七条", BASE),
            item("中华人民共和国劳动法", "第三十一条", BASE),
        ]
        assert len(sp.dedupe(same_tier, "提前多久辞职")) == 2
        print("[PASS] 同级别条文不去重（两条都可能是标准答案）")

        cross_tier = [
            item("中华人民共和国劳动合同法", "第八十七条", BASE),
            item("中华人民共和国劳动合同法实施条例", "第二十五条", BASE),
        ]
        kept = sp.dedupe(cross_tier, "违法解除赔偿")
        assert [x["law_name"] for x in kept] == ["中华人民共和国劳动合同法"]
        print("[PASS] 逐字复述的行政法规被法律顶掉")

        higher_later = [
            item("中华人民共和国劳动合同法实施条例", "第二十五条", BASE),
            item("中华人民共和国劳动合同法", "第八十七条", BASE),
        ]
        kept = sp.dedupe(higher_later, "违法解除赔偿")
        assert [x["law_name"] for x in kept] == ["中华人民共和国劳动合同法"]
        print("[PASS] 更权威的来源即使后到也能顶替原位置")

        judicial = [
            item("中华人民共和国劳动合同法", "第三十八条", BASE),
            item("最高人民法院关于审理劳动争议案件适用法律问题的解释（一）", "第十五条", BASE),
        ]
        assert len(sp.dedupe(judicial, "被迫解除")) == 2
        print("[PASS] 司法解释属于细化规则，不参与互斥")

        local = [
            item("工伤保险条例", "第十七条", BASE),
            item("湖北省工伤保险实施办法", "第十三条", BASE),
        ]
        assert len(sp.dedupe(local, "在湖北工伤，单位不申报怎么办")) == 2
        assert len(sp.dedupe(local, "单位不申报怎么办")) == 1
        print("[PASS] 点名省份时保护地方规定，未点名时按来源级别互斥")

        with patch.object(sp.config, "USE_SOURCE_DEDUPE", False):
            assert len(sp.dedupe(cross_tier, "违法解除赔偿")) == 2
        print("[PASS] 总开关可关闭互斥")

    print("\n结果：6/6 通过")


if __name__ == "__main__":
    main()
