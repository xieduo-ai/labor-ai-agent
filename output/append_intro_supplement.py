# -*- coding: utf-8 -*-
"""
在用户当前精简版《作品介绍文档（提交版）》文末追加一节
「作品介绍补充」：只正面回答表单 7 项里缺失的 (1)(6)(7)，
不恢复被用户删掉的速览，不改任何原有文字/表格/图片。
"""
from copy import deepcopy
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
import hashlib

P = "E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯/明契·用工合规AI Agent-作品介绍文档（提交版）.docx"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

doc = Document(P)
paras = doc.paragraphs
body = doc.element.body
sectPr = body.find(qn("w:sectPr"))


def find(style, minlen=0, start=70):
    for x in paras[start:]:
        if x.style.name != style or len(x.text.strip()) < minlen:
            continue
        if x._p.findall(".//" + qn("w:fldChar")):
            continue
        return deepcopy(x._p)
    raise RuntimeError("no template: " + style)


TPL_H1 = find("Heading 1", 3)
TPL_H2 = find("Heading 2", 3)
TPL_P = find("Normal", 20)

TPL_BREAK = None
for x in paras:
    for br in x._p.findall(".//" + qn("w:br")):
        if br.get(qn("w:type")) == "page":
            TPL_BREAK = deepcopy(x._p)
            break
    if TPL_BREAK is not None:
        break


def clone(tpl, text):
    x = deepcopy(tpl)
    ts = x.findall(".//" + qn("w:t"))
    if not ts:
        r = OxmlElement("w:r")
        t = OxmlElement("w:t")
        r.append(t)
        x.append(r)
        ts = [t]
    ts[0].text = text
    ts[0].set(XML_SPACE, "preserve")
    for t in ts[1:]:
        r = t.getparent()
        if r is not None and r.getparent() is not None:
            r.getparent().remove(r)
    return x


def add(el):
    sectPr.addprevious(el)


# 变更前后比对基线
before_text = [x.text for x in paras]
before_tables = [[c.text for r in t.rows for c in r.cells] for t in doc.tables]
before_blobs = [
    hashlib.md5(doc.part.related_parts[s._inline.graphic.graphicData.pic.blipFill.blip.embed].blob).hexdigest()
    for s in doc.inline_shapes
]

if TPL_BREAK is not None:
    add(clone(TPL_BREAK, ""))

add(clone(TPL_H1, "作品介绍补充（对应表单第 6 项要求）"))
add(clone(TPL_P,
    "本节仅补充作品介绍文档 7 项具体要求中前文未正面回答的 3 项；其余 4 项已在技术详述中覆盖："
    "(2) 项目亮点见第七章，(3) AI 测试技术落地见 §4.6 与 §6.1～6.4，"
    "(4) 关键技术见第三、四章，(5) 项目相关的图片/照片见全文 15 张图注。"
    "团队「明契」：队长谢多（中南财经政法大学·劳动关系 + 人工智能双学位，负责全部开发实现）、"
    "组员胡杉（中南财经政法大学·信息安全专业，需求梳理 / 实测反馈 / 材料校对）、指导教师陈旭；"
    "参赛赛道为 A 组 AI WEB 网页开发挑战赛。"))

add(clone(TPL_H2, "（1）项目详情及使用方式"))
add(clone(TPL_P,
    "明契·用工合规 AI Agent 面向劳动者与中小企业 HR，把劳动合同逐条审查、带原文引用的劳动法问答与赔偿金计算"
    "做成同一套可核验的 RAG 管线。浏览器打开在线版 https://mingqi-75a2b.containers.snapdeploy.app/ 即可使用，无需安装；"
    "Streamlit 复现版 https://labor-ai-agent-4k7w5pjajymvfsvwcdwkwd.streamlit.app/ 用于评测复现；"
    "源码 https://github.com/xieduo-ai/labor-ai-agent （Public / MIT / 65 次提交）。三条使用路径："
    "① 首页点「我是劳动者」进入 /agent，选「快速问答」或「深度分析」，用口语描述情况，得到带法条引用的回答与侧栏类案；"
    "② 在 /review 粘贴合同正文或上传 txt / PDF / 合同照片，SSE 逐条返回风险卡与修改建议，"
    "汇总区给出引用有效率、摘录逐字率，可导出 Markdown 报告；"
    "③ 在 /worker/calculator 选「解除 / 终止类」或「专项索赔类」，填月薪与工龄，得到计算明细与依据"
    "（如 3×8000×2 = ¥48,000，第 87 条）。拍照上传会先回显识别原文供人工核对，可改错字后重审。"
    "本地复现见 README 与 .env.example；输出为辅助参考，不构成法律意见。"))

add(clone(TPL_H2, "（6）项目之前是否发表过或获奖，请说明"))
add(clone(TPL_P,
    "按团队截至提交日实际情况如实填写：本项目为首次参赛，此前未在学术论文 / 期刊 / 会议发表，"
    "也未在其他赛事参赛或获奖。已在 GitHub 公开（MIT License）并部署可公开访问的在线 Demo，"
    "这属于公开开源与参赛演示，不属于发表或获奖；项目未商业化、未授权第三方使用，"
    "在线 Demo 仅作参赛演示，不对外提供商业服务。"))

add(clone(TPL_H2, "（7）若项目是在其他项目基础上优化，请说明优化部分"))
add(clone(TPL_P,
    "是——基于本人早期开发的 Streamlit 单页原型（同一作者、同一仓库 app.py）做 Web 化重构，"
    "非基于第三方项目或他人代码，Git 历史完整可查：前端由 Streamlit 换为 Next.js App Router，"
    "新增 FastAPI 后端与 SSE 流式接口、多模态识别、真 Function Calling Agent、赔偿计算服务，"
    "补齐 Dockerfile、环境变量模板与评测集；src/ 下的检索管线、闭集引用、合同审查逻辑与评测集沿用原型，"
    "因此第六章评测数字仍然有效。本轮又在同一仓库完成 9 次增量提交优化"
    "（提交数 53→65，12 次提交合计 28 文件 +3805 / −675 行）：入口改名与单入口双模式"
    "（30e39c8 / 2b77117）、领域前置判定（01d496b）、32 条可核验案例与引用白名单（80d9056）、"
    "三栏结构化与计算器情形扩容（0da2280 / 21fde74）、单进程备用镜像（4e37668）、"
    "Markdown 表格渲染与域名 minqi 修正（c5e9c68 / 4dbcffe）。"
    "本轮未改动检索与审查核心，属于能力扩展而非替换；第三方依赖均为公开开源组件，"
    "语料为公开发布的法律法规文本。"))

# 重新打开时提示更新目录域，让新增章节自动进目录
settings = doc.settings.element
if settings.find(qn("w:updateFields")) is None:
    uf = OxmlElement("w:updateFields")
    uf.set(qn("w:val"), "true")
    settings.append(uf)

doc.save(P)

# ---------- 校验 ----------
d2 = Document(P)
after_paras = [x.text for x in d2.paragraphs]
after_tables = [[c.text for r in t.rows for c in r.cells] for t in d2.tables]
after_blobs = [
    hashlib.md5(d2.part.related_parts[s._inline.graphic.graphicData.pic.blipFill.blip.embed].blob).hexdigest()
    for s in d2.inline_shapes
]
print("原有段落数:", len(before_text), "->", len(after_paras), "（新增", len(after_paras) - len(before_text), "段）")
print("原有文字逐段未变:", after_paras[: len(before_text)] == before_text)
print("表格数:", len(before_tables), "->", len(after_tables), " 内容未变:", before_tables == after_tables)
print("图片数:", len(before_blobs), " 15 张二进制全未变:", before_blobs == after_blobs)
print("追加内容:")
for t in after_paras[len(before_text):]:
    if t.strip():
        print("   ", d2.paragraphs[after_paras.index(t)].style.name, "|", t[:70])
print("updateFields:", d2.settings.element.find(qn("w:updateFields")) is not None)
