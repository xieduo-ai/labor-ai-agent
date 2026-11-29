# -*- coding: utf-8 -*-
"""按用户要求重排：删掉文末「作品介绍补充」整节；
把 (6)(7) 两点编成新的第八章插在「总结与展望」前，原第八章改为第九章；
同步更新目录缓存条目与正文标题。第 (1) 点不再补。"""
from copy import deepcopy
from docx import Document
from docx.oxml.ns import qn
import hashlib, os

P = "E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯/明契·用工合规AI Agent-作品介绍文档（提交版）.docx"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

doc = Document(P)
paras = doc.paragraphs
body = doc.element.body


def ptxt(el):
    return "".join(t.text or "" for t in el.findall(".//" + qn("w:t"))).strip()


def clone_para(tpl, text):
    """普通段落：替换首个 w:t，删掉其余 run，保留原格式。"""
    x = deepcopy(tpl)
    ts = x.findall(".//" + qn("w:t"))
    ts[0].text = text
    ts[0].set(XML_SPACE, "preserve")
    for t in ts[1:]:
        r = t.getparent()
        if r is not None and r.getparent() is not None:
            r.getparent().remove(r)
    return x


def clone_toc(tpl, title):
    """目录域段落：只改标题文字 w:t[0]，保留页码 run 与域结构。"""
    x = deepcopy(tpl)
    ts = x.findall(".//" + qn("w:t"))
    ts[0].text = title
    ts[0].set(XML_SPACE, "preserve")
    return x


# ---------- 模板（删除前先留副本） ----------
TPL_H1 = deepcopy(next(p._p for p in paras if p.style.name == "Heading 1" and ptxt(p._p) == "八、总结与展望"))
TPL_H2 = deepcopy(next(p._p for p in paras if p.style.name == "Heading 2" and ptxt(p._p).startswith("7.3")))
TPL_P = deepcopy(paras[251]._p)          # 补充节里 (7) 的正文段，runs=1
TPL_TOC1 = deepcopy(paras[63]._p)        # toc 1「八、总结与展望」
TPL_TOC2 = deepcopy(paras[62]._p)        # toc 2「7.3 交互模式创新」

OLD_P6 = ptxt(paras[249]._p)             # (6) 正文
OLD_P7 = ptxt(paras[251]._p)             # (7) 正文

before_tables = [[c.text for r in t.rows for c in r.cells] for t in doc.tables]
before_blobs = [
    hashlib.md5(doc.part.related_parts[s._inline.graphic.graphicData.pic.blipFill.blip.embed].blob).hexdigest()
    for s in doc.inline_shapes
]

# ---------- 1) 删除文末补充节（最后一个分页符段落起，到 sectPr 前） ----------
kids = list(body)
breaks = [
    i for i, e in enumerate(kids)
    if e.tag == qn("w:p") and any(b.get(qn("w:type")) == "page" for b in e.findall(".//" + qn("w:br")))
]
start = breaks[-1]
removed = 0
for e in kids[start:]:
    if e.tag == qn("w:sectPr"):
        break
    body.remove(e)
    removed += 1
print("删除文末补充节元素:", removed, "（应为 9）")

# ---------- 2) 定位原第八章标题 ----------
old_ch8 = next(p._p for p in doc.paragraphs if p.style.name == "Heading 1" and ptxt(p._p) == "八、总结与展望")

# ---------- 3) 插入新的第八章（在原第八章之前） ----------
new_items = [
    (TPL_H1, "八、作品发表与优化说明"),
    (TPL_H2, "8.1 是否发表过或获奖"),
    (TPL_P, "对应表单第 6 项要求（6）。" + OLD_P6),
    (TPL_H2, "8.2 基于其他项目的优化部分"),
    (TPL_P, "对应表单第 6 项要求（7）。" + OLD_P7),
]
for tpl, text in new_items:
    old_ch8.addprevious(clone_para(tpl, text))

# ---------- 4) 原第八章改第九章 ----------
ts = old_ch8.findall(".//" + qn("w:t"))
ts[0].text = "九、总结与展望"
ts[0].set(XML_SPACE, "preserve")

# ---------- 5) 目录缓存同步 ----------
toc_ch8 = next(p._p for p in doc.paragraphs if p.style.name == "toc 1" and ptxt(p._p).startswith("八、总结与展望"))
tts = toc_ch8.findall(".//" + qn("w:t"))
tts[0].text = "九、总结与展望"
tts[0].set(XML_SPACE, "preserve")
for tpl, title in [
    (TPL_TOC1, "八、作品发表与优化说明"),
    (TPL_TOC2, "8.1 是否发表过或获奖"),
    (TPL_TOC2, "8.2 基于其他项目的优化部分"),
]:
    toc_ch8.addprevious(clone_toc(tpl, title))

# 打开时提示更新域（页码与各条目会自动重建）
settings = doc.settings.element
if settings.find(qn("w:updateFields")) is None:
    from docx.oxml import OxmlElement
    uf = OxmlElement("w:updateFields")
    uf.set(qn("w:val"), "true")
    settings.append(uf)

TMP = P.replace(".docx", ".__tmp2__.docx")
doc.save(TMP)
try:
    os.replace(TMP, P)
    FINAL = P
    print("✅ 已原地覆盖目标文件")
except Exception as e:
    FINAL = TMP
    print("⚠️ 目标被占用，结果暂存于:", TMP, "|", type(e).__name__)

# ---------- 校验 ----------
d2 = Document(FINAL)
allp = d2.paragraphs
print("\n=== 一级标题顺序 ===")
for i, p in enumerate(allp):
    if p.style.name == "Heading 1":
        print(f"  [{i:3d}] {p.text.strip()[:50]}")
print("\n=== 新增小节 ===")
for i, p in enumerate(allp):
    if p.style.name == "Heading 2" and ("8.1" in p.text or "8.2" in p.text):
        print(f"  [{i:3d}] {p.text.strip()}")
print("\n=== 目录尾部条目 ===")
for p in allp[:75]:
    if p.style.name.startswith("toc") and ptxt(p._p).startswith(("七、", "八、", "九、", "附录", "8.")):
        print(f"  {p.style.name:6s} {ptxt(p._p)[:60]}")
text = "\n".join(p.text for p in allp)
print("\n=== 内容检查 ===")
for k, ok in [
    ("文末补充节已删", "作品介绍补充（对应表单第 6 项要求）" not in text),
    ("(1) 使用方式补充已删", "（1）项目详情及使用方式" not in text),
    ("(6) 内容在", "首次参赛" in text and "不属于发表或获奖" in text),
    ("(7) 内容在", "Streamlit" in text and "30e39c8" in text),
    ("九、总结与展望", "九、总结与展望" in text),
    ("无残留『八、总结与展望』正文标题", not any(p.text.strip() == "八、总结与展望" and p.style.name == "Heading 1" for p in allp)),
]:
    print(f"  {'✅' if ok else '❌'} {k}")
print("\n=== 原有素材未动 ===")
after_tables = [[c.text for r in t.rows for c in r.cells] for t in d2.tables]
after_blobs = [
    hashlib.md5(d2.part.related_parts[s._inline.graphic.graphicData.pic.blipFill.blip.embed].blob).hexdigest()
    for s in d2.inline_shapes
]
print("  段落", len(allp), "表格", len(d2.tables), "图片", len(d2.inline_shapes))
print("  15 张表内容未变:", before_tables == after_tables)
print("  15 张图二进制未变:", before_blobs == after_blobs)
