"""外部模型服务故障时的检索降级测试，不发起网络请求。

运行：python eval/test_retrieval_fallback.py
"""
import sys
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import src.qa as qa
import src.retrieve as retrieve


def main():
    with (
        patch.object(retrieve, "embed", side_effect=RuntimeError("模拟余额耗尽")),
        patch.object(retrieve, "rewrite_queries", return_value=[]),
        patch.object(
            retrieve,
            "rerank",
            side_effect=lambda _q, docs, top_n: [(i, None) for i in range(min(top_n, len(docs)))],
        ),
    ):
        hits = retrieve.search("未签书面劳动合同 二倍工资", top_k=5)
        assert hits, "向量故障后仍应返回本地 BM25 候选"
        assert len(hits) <= 5
        assert all(h.get("law_name") and h.get("article_no") and h.get("text") for h in hits)
    print("[PASS] 向量服务故障时降级为 BM25，返回真实条文且不中断")

    with (
        patch.object(retrieve, "embed", side_effect=RuntimeError("模拟余额耗尽")),
        patch.object(retrieve, "rewrite_queries", side_effect=RuntimeError("不应被意外吞掉")),
    ):
        try:
            retrieve._rank_one("加班费", retrieve._load(), 20)
        except RuntimeError as e:
            # 这里只验证 _rank_one 的降级边界；rewrite_queries 在更外层单独降级。
            raise AssertionError(f"向量异常未被 _rank_one 捕获：{e}") from e
    print("[PASS] 召回核心函数自身可独立降级")

    degraded_hits = [{
        "law_name": "中华人民共和国劳动合同法",
        "article_no": "第八十五条",
        "text": "测试条文",
        "chapter": "第七章",
        "score": None,
    }]
    # qa.answer 入口会先跑 config.sanity_check()：用例自带假密钥，避免像 CI 那样
    # 把密钥清空时直接抛「缺少配置」；chat 与检索都已 mock，不会真的发请求。
    with (
        patch.object(qa, "search_multi", return_value=(degraded_hits, SimpleNamespace(intents=["工资"]))),
        patch.object(qa, "chat") as mocked,
        patch.object(qa.config, "LLM_API_KEY", "test-key"),
        patch.object(qa.config, "EMBED_API_KEY", "test-key"),
    ):
        result = qa.answer("降级时会不会崩溃")
        assert result["insufficient"] is True
        assert "无法完成条文相关性核验" in result["answer"]
        assert "现有法规库中没有足够依据" not in result["answer"]
        mocked.assert_not_called()
    print("[PASS] 重排无分数时问答层保守拒答，不再对 None 做数值转换")

    print("\n结果：3/3 通过")


if __name__ == "__main__":
    main()
