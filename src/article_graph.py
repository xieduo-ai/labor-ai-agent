"""法条关系：解析条文正文里的「依照本法第X条」/「《某法》第Y条」，
构建 1-hop 邻接表。

只做「同法引用」和「显式点名法律名的跨法引用」两类，不做语义相似度连边：
语义相似已经由检索负责，图只补「条文之间确实互相引用」这种硬关系。
678 条法条在内存里建一张表不到 50ms，不需要图数据库。
"""
import re

_CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_UNITS = {"十": 10, "百": 100}

_ART_RE = re.compile(r"第([一二三四五六七八九十百零〇0-9]+)条")
_CROSS_RE = re.compile(r"《([^》]{2,40})》\s*第([一二三四五六七八九十百零〇0-9]+)条")


def cn_to_int(s: str) -> int | None:
    """「八十七」「一百零一」「87」-> 87 / 101 / 87。解析不了返回 None。"""
    s = (s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total, cur = 0, 0
    for ch in s:
        if ch in _CN_DIGITS:
            cur = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            if cur == 0:
                cur = 1
            total += cur * _CN_UNITS[ch]
            cur = 0
        else:
            return None
    return total + cur


def _resolve_law(short: str, laws: dict[str, dict]) -> str | None:
    if short in laws:
        return short
    for full in laws:
        if short in full or full in short:
            return full
    return None


def build_graph(chunks: list[dict]) -> dict[tuple[str, str], list[tuple[str, str]]]:
    """返回 {(法律名, 条号): [(目标法律名, 目标条号), ...]}，每条最多 4 个后继。"""
    laws: dict[str, dict[int, str]] = {}
    for c in chunks:
        laws.setdefault(c["law_name"], {})[c.get("article_num")] = c["article_no"]

    graph: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for c in chunks:
        law, num, text = c["law_name"], c.get("article_num"), c.get("text", "")
        targets: list[tuple[str, str]] = []
        cross_spans: list[tuple[int, int]] = []

        # 1) 显式点名法律：《劳动合同法》第八十七条
        for m in _CROSS_RE.finditer(text):
            cross_spans.append(m.span())
            target_law = _resolve_law(m.group(1), laws)
            n = cn_to_int(m.group(2))
            if target_law and n in laws[target_law]:
                targets.append((target_law, laws[target_law][n]))

        # 2) 同法引用：本法第X条；跳过已经被跨法引用匹配掉的那段
        for m in _ART_RE.finditer(text):
            if any(a <= m.start() < b for a, b in cross_spans):
                continue
            n = cn_to_int(m.group(1))
            if n and n != num and n in laws.get(law, {}):
                targets.append((law, laws[law][n]))

        uniq: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for t in targets:
            if t == (law, c["article_no"]) or t in seen:
                continue
            seen.add(t)
            uniq.append(t)
        if uniq:
            graph[(law, c["article_no"])] = uniq[:4]
    return graph


if __name__ == "__main__":
    import sys
    sys.path.insert(0, ".")
    from src.retrieve import _load

    graph = build_graph(_load()["chunks"])
    print(f"节点 {len(graph)} 个，边 {sum(len(v) for v in graph.values())} 条")
    for key in [("中华人民共和国劳动合同法", "第八十七条"),
                ("中华人民共和国劳动合同法", "第四十六条")]:
        print(key, "->", graph.get(key))
