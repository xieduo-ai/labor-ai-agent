"""法理排序的闭集约束测试，不调用模型。

运行：python eval/test_legal_rank.py
"""
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import src.legal_rank as lr

# 用例自己不读 .env：显式给一个假密钥，保证「缺密钥提前返回」不会把下面几条
# 断言变成空过（CI 里密钥是清空的，chat 已 mock，不会真的发请求）。
_KEY = "test-key"


def candidates(n=8):
    return [
        {"law_name": "测试法", "article_no": f"第{i}条", "text": f"条文{i}", "score": 0.5}
        for i in range(1, n + 1)
    ]


def main():
    lr._CACHE.clear()

    with patch.object(lr.config, "LLM_API_KEY", _KEY), patch.object(lr, "chat") as mocked:
        assert lr.legal_rerank("问题", candidates(3), top_k=5) is None
        mocked.assert_not_called()
    print("[PASS] 候选不足时不浪费模型调用")

    with patch.object(lr.config, "USE_LEGAL_RANK", True), patch.object(lr.config, "LLM_API_KEY", _KEY), patch.object(lr, "chat", return_value='{"issues":["工资支付形式"],"ranked":[{"index":3,"reason":"直接规定支付形式"},{"index":99},{"index":3},{"index":2,"reason":"补充规定"}]}'):
        out = lr.legal_rerank("微信发工资可以吗", candidates(), top_k=4)
        assert [x["article_no"] for x in out] == ["第3条", "第2条", "第1条", "第4条"]
        assert out[0]["match_reason"] == "直接规定支付形式"
        assert all(x["law_name"] == "测试法" for x in out)
    print("[PASS] 越界与重复下标被过滤，结果只能来自候选闭集")

    with patch.object(lr.config, "USE_LEGAL_RANK", True), patch.object(lr.config, "LLM_API_KEY", _KEY), patch.object(lr, "chat", return_value="不是 JSON"):
        assert lr.legal_rerank("另一个未缓存问题", candidates(), top_k=4) is None
    print("[PASS] 模型输出异常时返回 None，由调用方退回语义重排")

    with patch.object(lr.config, "USE_LEGAL_RANK", True), patch.object(lr.config, "LLM_API_KEY", _KEY), patch.object(lr, "chat", return_value='{"ranked":[]}'):
        assert lr.legal_rerank("没有有效排序的问题", candidates(), top_k=4) is None
    print("[PASS] 空排序不覆盖原有检索结果")

    with patch.object(lr.config, "USE_LEGAL_RANK", False), patch.object(lr.config, "LLM_API_KEY", _KEY), patch.object(lr, "chat") as mocked:
        assert lr.legal_rerank("关闭开关的问题", candidates(), top_k=4) is None
        mocked.assert_not_called()
    print("[PASS] 配置开关可关闭法理排序")

    print("\n结果：5/5 通过")


if __name__ == "__main__":
    main()
