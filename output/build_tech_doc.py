# -*- coding: utf-8 -*-
"""基于组员初版技术文档生成修订版：替换截图 + 修正与当前项目不符的内容。

不改动原件；输出到 参赛/传智杯/明契·用工合规AI Agent技术文档-修订版.docx
"""
import re
import shutil
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.shared import Inches

SRC = Path("D:/微信/xwechat_files/wxid_bzn9v6065pd422_94a8/msg/file/2026-11/明契·用工合规AI Agent技术文档（1）.docx")
ASSETS = Path("E:/projects/labor-ai-agent/output/new_doc_assets")
OUT = Path("E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯/明契·用工合规AI Agent技术文档-修订版.docx")
OLD_SHOTS = Path("E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯/截图")

# ---------------------------------------------------------------- 文字修订
# (原文, 新文)；按顺序执行，跳过未命中的项并记入报告
REPLACEMENTS = [
    # 封面 / 版本
    ("时间：2026-11-10", "时间：2026-11-12"),
    ("共53次增量提交", "共65次增量提交"),
    # 命名：智能助手 -> 劳动者助手
    ("带原文引用的智能对话", "带原文引用的劳动者助手"),
    ("智能对话（双模式）", "劳动者助手（双模式）"),
    ("5.3智能对话（/agent，双模式统一入口）", "5.3劳动者助手（/agent，双模式统一入口）"),
    ("5.3智能对话（/agent，双模式统一入口）", "5.3劳动者助手（/agent，双模式统一入口）"),  # 目录域 + 正文标题各一处
    ("图7 智能对话页：双模式切换与类案侧栏", "图7 劳动者助手页：三栏结构化布局与类案侧栏"),
    ("图1 GitHub开源仓库首页", "图1 GitHub开源仓库首页（Public / MIT / 65 次提交）"),
    ("图10 赔偿金计算器", "图10 赔偿金计算器：解除 / 终止类（违法解除 2N，¥40,000）"),
    ("图12 审查汇总区：法条边界判对、不误报", "图12 拍照识别回显与审查汇总区：三年期合同判对、不误报"),
    ("图13 Railway双服务自动部署面板", "图13 Railway 两个独立项目部署面板"),
    # 完成度 / 架构：组件数与接口清单
    ("5个页面，8个可复用组件", "4 个功能页 + 1 个旧路由重定向页，10 个可复用组件"),
    ("（5页面+8组件）", "（4 功能页 + 1 重定向页，10 组件）"),
    ("components/共8个可复用组件", "components/ 共 10 个可复用组件"),
    ("SiteNav/RichText/ReviewParts/AgentPlan/SourceList/VoiceInput/ExportReport",
     "SiteNav/RichText/ReviewParts/AgentPlan/SourceList/VoiceInput/ExportReport/HomeCases/RelatedPanel/StructuredAnswer"),
    ("/api/qa、/api/calc、/api/health，以及api/review_stream.py",
     "/api/qa、/api/calc、/api/health、/api/transcribe，以及 api/review_stream.py"),
    # 部署：两个独立项目 + 备用镜像
    ("Railway双服务，GitHub push自动构建", "Railway 两个独立项目 + 单进程备用镜像，GitHub push 自动构建"),
    ("Railway双项目（后端Docker/前端Next.js）", "Railway 两个独立项目（后端 Docker / 前端 Next.js）+ 单进程备用镜像"),
    # 消融实验：第 ④ 组真实值
    ("77.5%(31/40)", "80.0%(32/40)"),
    # 计算器：两类情形（用户明确要求）
    ("输入离职前12个月平均月薪、工作年限（可填小数）、解除原因（违法辞退/合法裁员协商解除/医疗期满不胜任未提前通知/合同到期不续签），可选填当地社平工资。按第47/87条确定性计算N、2N、N+1，含三倍社平封顶与12年年限上限；结果区展示公式、金额、capped标记与N/2N白话释义。当地社平工资不填则按实发工资计算并提示未做封顶校验——不编造当地数据。规则唯一实现在src/compensation.py，前端计算器与Agent工具都通过/api/calc调用，避免同一法条口径写两遍。",
     "计算器按口径分为两类、共覆盖 11 类高频情形。① 解除 / 终止类（普通口径）：输入离职前 12 个月平均月薪、工作年限（可填小数）、解除情形（违法解除 / 终止、协商解除、经济性裁员、医疗期满或不胜任、客观情况重大变化、合同到期不续签、试用期不符合录用条件、严重违纪等），可选填当地社平工资，按第 40、46、47、87 条确定性计算 N、2N、N+1，含三倍社平封顶与 12 年年限上限。② 专项索赔类（独立计算口径）：未签书面劳动合同二倍工资差额（第 82 条）、未休年休假工资、加班费追索（延时 / 休息日 / 法定节假日，第 44 条）等，这类不依赖工作年限，改用月计薪天数 21.75、加班小时数与倍率单独计算。两类共用同一结果区，展示逐行计算明细、金额、依据条号与白话释义；当地社平工资不填则按实发工资计算并提示未做封顶校验——不编造当地数据。规则唯一实现在 src/compensation.py，前端计算器与 Agent 工具都通过 /api/calc 调用，避免同一法条口径写两遍。两类各配一张界面截图（图10 与新增专项索赔图），因为金额构成与输入字段完全不同。"),
    # 5.5 标题补两类
    ("5.5赔偿计算器（/worker/calculator）", "5.5赔偿计算器（/worker/calculator）：解除 / 终止类与专项索赔类"),
    # 5.1 首页补案例区
    ("首屏下方用纵向渐变过渡到深色数据区与三张主题卡，避免明暗断层。",
     "首屏下方用纵向渐变过渡到深色数据区与三张主题卡，避免明暗断层；再往下是「典型劳动争议案例」区，收录 32 条带案号 / 法院 / 要旨的可核验案例，按争议类型分级筛选，点击卡片可跳转原始出处核验。"),
    # 4.8 AI 安全补领域前置判定
    ("（6）隐私：不落库、不上传第三方，报告在浏览器本地生成，页面footer明示「不构成法律意见」。",
     "（6）隐私：不落库、不上传第三方，报告在浏览器本地生成，页面 footer 明示「不构成法律意见」；（7）领域前置判定：src/domain_guard.py 用闭集关键词做确定性领域分类，在进入检索与工具循环之前先判断问题是否属于劳动用工领域；判定为越界时直接返回固定边界说明，不检索、不调用任何工具、不生成类案、不输出法条引用，界面显示黄色提示并清空右栏资料，从入口处堵住「不在服务范围却硬答、顺手编法条」这一失败模式。/api/qa 与 /api/agent/stream 共用同一判定，口径一致。"),
    # 6.5 部署补备用镜像
    ("（4）密钥：平台环境变量注入，不出现在公开仓库；env.example / frontend/env.example提供模板。",
     "（4）密钥：平台环境变量注入，不出现在公开仓库；env.example / frontend/env.example 提供模板；（5）访问冗余：另有 serve_all.py 单进程备用镜像，同一 FastAPI 进程同源托管静态前端与 /api/*，前端静态导出时把 NEXT_PUBLIC_API_BASE 置空即走同源、无需跨域配置，用于国内部分网络对 Railway 边缘不可达时的评审访问兜底，与主站共用同一套源码与评测口径。"),
    # 6.4 补本轮真实缺陷复盘
    ("已知局限（主动揭短）：",
     "本轮补充（2026-11-12 线上实测）：拍照识别偶发上游 500（视觉模型返回 code 50507 Request failed: Unknown error），叠加客户端 120s 超时与重试会撞上平台 60s SSE 请求上限，浏览器拿到半截流后报 network error、识别原文不回填。已确认模型本身可用（连测 3 次全部成功，识别逐字正确），定位为供应商偶发故障被重试策略放大；短期处理为刷新重传，下一步把视觉调用超时压到 25s、retries 降为 1，让失败在 60s 前主动推一条明确的中文 error 事件，而不是空等到网关掐断。\n已知局限（主动揭短）："),
]

CAP_RE = re.compile(r"^图\s*(\d+)\s")


def replace_in_paragraph(para, old, new):
    """优先 run 级精确替换；跨 run 时合并到第一个 run（跳过目录域段落）。"""
    # 目录域含 fldChar/instrText，不可整体重写
    has_field = bool(para._p.findall(".//" + qn("w:fldChar")))
    hits = 0
    for run in para.runs:
        if old in run.text:
            run.text = run.text.replace(old, new)
            hits += 1
    if hits:
        return hits
    if has_field:
        return 0
    full = para.text
    if old in full and para.runs:
        merged = full.replace(old, new)
        para.runs[0].text = merged
        for r in para.runs[1:]:
            r.text = ""
        return 1
    return 0


def iter_all_paragraphs(doc):
    for p in doc.paragraphs:
        yield p
    for t in doc.tables:
        for row in t.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    yield p
    for sec in doc.sections:
        for p in sec.header.paragraphs:
            yield p
        for p in sec.footer.paragraphs:
            yield p


def insert_picture_after(doc, anchor_para, img_path, width_in=5.77):
    """在锚点段落后插入图片段落，返回图片段落。"""
    new_p = OxmlElement("w:p")
    anchor_para._p.addnext(new_p)
    para = Paragraph(new_p, anchor_para._parent)
    para.alignment = anchor_para.alignment
    from PIL import Image
    with Image.open(img_path) as im:
        w, h = im.size
    para.add_run().add_picture(str(img_path), width=Inches(width_in), height=Inches(width_in * h / w))
    return para


def insert_caption_after(doc, anchor_para, text):
    """复制锚点图注段落的版式（段落属性 + run 属性），只换文字。"""
    import copy
    new_p = copy.deepcopy(anchor_para._p)
    # 清掉正文 runs，保留 pPr
    for child in list(new_p):
        if child.tag != qn("w:pPr"):
            new_p.remove(child)
    anchor_para._p.addnext(new_p)
    para = Paragraph(new_p, anchor_para._parent)
    # 沿用锚点图注第一个 run 的 rPr
    src_rpr = None
    for r in anchor_para.runs:
        if r.text.strip():
            src_rpr = r._r.find(qn("w:rPr"))
            break
    run = para.add_run()
    if src_rpr is not None:
        run._r.insert(0, copy.deepcopy(src_rpr))
    run.text = text
    return para


def main():
    doc = Document(str(SRC))
    report = {"replaced": [], "missed": []}

    # ---- 1) 文字修订
    for old, new in REPLACEMENTS:
        n = 0
        for p in iter_all_paragraphs(doc):
            n += replace_in_paragraph(p, old, new)
        if n:
            report["replaced"].append((old[:34], n))
        else:
            report["missed"].append(old[:60])

    # ---- 2) 删除重复的「拍照识别回显」图位（图片段落 + 图注段落）
    #    依据用户判断：该图与「审查汇总区」重复，汇总图里同样含识别回显
    removed = 0
    for p in list(doc.paragraphs):
        if p.text.strip().startswith("图11 拍照上传合同的识别原文回显"):
            prev = p._p.getprevious()
            # 前一个兄弟段落是图片段落
            if prev is not None and prev.findall(".//" + qn("w:drawing")):
                prev.getparent().remove(prev)
                removed += 1
            p._p.getparent().remove(p._p)
            break
    report["removed_shot"] = removed

    # ---- 3) 替换剩余 12 张原有图片（按出现顺序）
    # 2 张沿用旧图：消融终端、Railway 面板；其余为新截图
    img_map = [
        ("图01_GitHub65commits.png", None),      # 原图1  GitHub（65 commits）
        ("图02_风险卡列表.png", None),           # 原图2  风险卡
        (None, "截图10.png"),                    # 原图3  消融（沿用）
        ("图04_首页双栏.png", None),             # 原图4  首页双栏
        ("图05_明暗聚焦.png", None),             # 原图5  明暗聚焦
        ("图06_流式审查.png", None),             # 原图6  流式审查
        ("图07_劳动者助手三栏.png", None),       # 原图7  劳动者助手三栏
        ("图08_快速问答.png", None),             # 原图8  快速问答
        ("图09_深度分析执行过程.png", None),     # 原图9  深度分析执行过程
        ("图10_计算器解除类.png", None),         # 原图10 计算器·解除/终止类
        ("图12_审查汇总区.png", None),           # 原图12 审查汇总区（含识别回显）
        (None, "截图12.png"),                    # 原图13 Railway（沿用）
    ]
    shapes = list(doc.inline_shapes)
    assert len(shapes) == len(img_map), f"图片数不符: {len(shapes)} vs {len(img_map)}"
    for i, (shape, (new_name, old_name)) in enumerate(zip(shapes, img_map), 1):
        path = (ASSETS / new_name) if new_name else (OLD_SHOTS / old_name)
        data = path.read_bytes()
        rid = shape._inline.graphic.graphicData.pic.blipFill.blip.embed
        part = doc.part.related_parts[rid]
        part._blob = data
        from PIL import Image
        import io
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
        shape.width = Inches(5.77)
        shape.height = Inches(5.77 * h / w)
        report["replaced"].append((f"IMG{i:02d} <- {path.name}", 1))

    # ---- 4) 插入 3 张新增图 + 图注
    def find_caption(prefix):
        for p in doc.paragraphs:
            if p.text.strip().startswith(prefix):
                return p
        return None

    # 4a 首页案例区：插在「图5 首页明暗聚焦交互」图注后
    cap5 = find_caption("图5 首页明暗聚焦交互")
    if cap5 is not None:
        pic = insert_picture_after(doc, cap5, ASSETS / "图14_首页案例区.png")
        insert_caption_after(doc, pic, "图X 首页典型劳动争议案例区（32 条可核验案例，按争议类型分级筛选）")
    # 4b 领域前置判定：插在「图8 快速问答」图注后
    cap8 = find_caption("图8 快速问答模式")
    if cap8 is not None:
        pic = insert_picture_after(doc, cap8, ASSETS / "图15_领域外边界提示.png")
        insert_caption_after(doc, pic, "图X 领域前置判定：越界问题的边界提示与右栏资料清空")
    # 4c 计算器专项索赔：插在「图10 赔偿金计算器」图注后
    cap10 = find_caption("图10 赔偿金计算器")
    if cap10 is not None:
        pic = insert_picture_after(doc, cap10, ASSETS / "图16_计算器专项索赔.png")
        insert_caption_after(doc, pic, "图X 赔偿金计算器：专项索赔类（加班费追索，¥6,896.55）")

    # ---- 5) 统一重编号所有图注（含新增的「图X」）
    #    只替换编号前缀，保留原有段落/字体属性，避免冲掉版式
    n = 0
    for p in doc.paragraphs:
        t = p.text.strip()
        m = CAP_RE.match(t)
        if not m and not t.startswith("图X "):
            continue
        n += 1
        for run in p.runs:
            if m and re.match(r"^图\s*\d+\s", run.text):
                run.text = re.sub(r"^图\s*\d+\s", f"图{n} ", run.text, count=1)
                break
            if t.startswith("图X ") and run.text.startswith("图X"):
                run.text = run.text.replace("图X", f"图{n}", 1)
                break
        else:
            # 兜底：编号被拆到多个 run，才退回整段重写
            rest = t.split(" ", 1)[1] if " " in t else ""
            if p.runs:
                p.runs[0].text = f"图{n} {rest}"
                for r in p.runs[1:]:
                    r.text = ""
            else:
                p.add_run().text = f"图{n} {rest}"
    report["caption_count"] = n

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUT))
    print("=== 生成完成 ===")
    print("输出:", OUT)
    print("大小: %.2f MB" % (OUT.stat().st_size / 1024 / 1024))
    print("\n--- 文字替换命中 ---")
    for k, c in report["replaced"]:
        if not k.startswith("IMG"):
            print(f"  x{c}  {k}")
    print("\n--- 未命中(需复核) ---")
    for k in report["missed"]:
        print("  MISS:", k)
    print("\n图注总数:", n)


if __name__ == "__main__":
    main()
