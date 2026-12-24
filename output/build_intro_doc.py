# -*- coding: utf-8 -*-
"""
基于《明契·用工合规AI Agent技术文档-修订版.docx》生成参赛提交用的
《作品介绍文档》：保留原 8 章 + 3 附录、15 张图、15 张表与目录域，
在目录之后前置「按评审 7 项要求编排的作品介绍速览」+ 团队信息表。
原件不改动。
"""
from copy import deepcopy
from pathlib import Path
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

BASE = Path("E:/WorkBuddy工作/labor-ai-agent-外部材料/参赛/传智杯")
SRC = BASE / "明契·用工合规AI Agent技术文档-修订版.docx"
DST = BASE / "明契·用工合规AI Agent-作品介绍文档（提交版）.docx"

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

doc = Document(str(SRC))
paras = doc.paragraphs


def find_tpl(style, min_len=0, need_runs=1, start=70):
    """只从正文（第一章起）取模板，避免误取封面的居中大字样式。"""
    for p in paras[start:]:
        if p.style.name != style:
            continue
        if p._p.findall(".//" + qn("w:fldChar")):
            continue
        if len(p.text.strip()) < min_len or len(p.runs) < need_runs:
            continue
        return deepcopy(p._p)
    raise RuntimeError("template not found: " + style)


TPL_NORMAL = find_tpl("Normal", 60)
TPL_H1 = find_tpl("Heading 1", 3)
TPL_H2 = find_tpl("Heading 2", 3)
TPL_PAGEBREAK = deepcopy(paras[69]._p)  # 含 w:br type=page

# 表格模板：取第 1 张表（3 列，表头带底纹）
TPL_TBL = deepcopy(doc.tables[0]._tbl)
TRS = TPL_TBL.findall(qn("w:tr"))
TPL_TR = deepcopy(TRS[0])
TC_HDR = [deepcopy(x) for x in TRS[0].findall(qn("w:tc"))]
TC_BODY = [deepcopy(x) for x in TRS[1].findall(qn("w:tc"))]


def first_rpr(tc):
    for r in tc.findall(".//" + qn("w:r")):
        rp = r.find(qn("w:rPr"))
        if rp is not None:
            return deepcopy(rp)
    return None


HDR_RPR = first_rpr(TC_HDR[0])
BODY_RPR = first_rpr(TC_BODY[0]) if len(TC_BODY) > 0 else None


def clone_para(tpl, text):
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


def make_table(rows):
    tbl = deepcopy(TPL_TBL)
    for tr in tbl.findall(qn("w:tr")):
        tbl.remove(tr)
    for ri, row in enumerate(rows):
        tr = deepcopy(TPL_TR)
        # 非表头行去掉「在各页重复表头」标记
        if ri > 0:
            trpr = tr.find(qn("w:trPr"))
            if trpr is not None:
                for th in trpr.findall(qn("w:tblHeader")):
                    trpr.remove(th)
        for tc in tr.findall(qn("w:tc")):
            tr.remove(tc)
        pool = TC_HDR if ri == 0 else (TC_BODY or TC_HDR)
        for ci, val in enumerate(row):
            tc = deepcopy(pool[min(ci, len(pool) - 1)])
            for p in tc.findall(qn("w:p")):
                tc.remove(p)
            p = OxmlElement("w:p")
            r = OxmlElement("w:r")
            rpr = deepcopy(HDR_RPR if ri == 0 else BODY_RPR)
            if rpr is None:
                rpr = OxmlElement("w:rPr")
            r.append(rpr)
            t = OxmlElement("w:t")
            t.set(XML_SPACE, "preserve")
            t.text = str(val)
            r.append(t)
            p.append(r)
            tc.append(p)
            tr.append(tc)
        tbl.append(tr)
    return tbl


# ---------- 插入位置：目录末分页符段落之后 ----------
anchor = paras[69]._p
inserted = {"h1": 0, "h2": 0, "para": 0, "table": 0}


def put(el, kind):
    global anchor
    anchor.addnext(el)
    anchor = el
    inserted[kind] += 1
    return el


def H1(text):
    return put(clone_para(TPL_H1, text), "h1")


def H2(text):
    return put(clone_para(TPL_H2, text), "h2")


def P(text):
    return put(clone_para(TPL_NORMAL, text), "para")


def T(rows):
    return put(make_table(rows), "table")


# ============ 封面：技术文档 -> 作品介绍文档 ============
cover = paras[8]._p.findall(".//" + qn("w:t"))
assert cover and cover[0].text.strip() == "技术文档", "封面标题不符"
cover[0].text = "作品介绍文档"
doc.core_properties.title = "明契·用工合规 AI Agent 作品介绍文档"
doc.core_properties.subject = "第九届传智杯 AI WEB 网页开发挑战赛（A组）作品介绍文档"

# 打开时提示更新域：新增「作品介绍速览」的标题会自动进入 Word 目录并修正页码
settings = doc.settings.element
if settings.find(qn("w:updateFields")) is None:
    uf = OxmlElement("w:updateFields")
    uf.set(qn("w:val"), "true")
    settings.append(uf)

# ============ 作品介绍速览 ============
H1("作品介绍速览（对应评审要求 7 项）")
P("本文档为第九届传智杯全国大学生数智创新与AI应用大赛 · AI WEB网页开发挑战赛（A组）的「作品介绍文档」提交件，按赛事表单第6项的7条具体要求逐项编排。本部分为按7项要求组织的速览；其后「一～八章 + 附录」为完整技术详述，两者数据一致，所有指标均可由公开仓库内脚本复现。")

H2("评审要求与本文档位置对照")
T([
    ["表单要求", "速览小节", "技术详述位置"],
    ["（1）描述项目详情及使用方式", "（1）项目详情及使用方式", "§1.1、§2.3、§5 各功能页"],
    ["（2）描述项目的亮点", "（2）项目的亮点", "§7 创新点说明"],
    ["（3）AI测试技术落地使用情况概述", "（3）AI测试技术落地使用情况概述", "§4.6、§6.1～6.4"],
    ["（4）描述项目中涉及的关键技术", "（4）涉及的关键技术", "§3 系统架构、§4 AI技术方案"],
    ["（5）项目相关的图片/照片", "（5）项目相关的图片/照片", "全文 15 张图注"],
    ["（6）项目之前是否发表过或获奖", "（6）是否发表过或获奖", "§1.3 开源情况"],
    ["（7）若基于其他项目优化，说明优化部分", "（7）基于其他项目的优化部分", "§1.3、§6.5、附录C"],
])

H2("团队与分工（含组员信息）")
T([
    ["角色", "成员", "分工与说明"],
    ["团队名称", "明契", "第九届传智杯全国大学生数智创新与AI应用大赛 · AI WEB网页开发挑战赛（A组）"],
    ["队长", "谢多（中南财经政法大学 · 劳动关系 + 人工智能双学位）", "系统设计与检索管线、前后端全部开发实现、评测集与消融实验、部署运维"],
    ["组员", "胡杉（中南财经政法大学 · 信息安全专业）", "需求梳理、功能实测反馈、参赛材料校对"],
    ["指导教师", "陈旭", "项目方向指导"],
])
P("团队信息与开源情况亦见 §1.3；GitHub 仓库 README 内含团队信息、环境配置说明与完整指标表。")

# ---- (1) ----
H2("（1）描述项目详情及使用方式")
P("明契·用工合规 AI Agent 是面向劳动者与中小企业 HR 的用工合规辅助系统：上传一份劳动合同，逐条给出风险等级、法条依据与修改建议；也可用口语提问获得带原文引用的劳动法解答，或按法定口径计算经济补偿与赔偿金。产品不替代律师、不出具法律意见书、不留存用户合同，页脚明示「不构成法律意见」。")
P("在线体验：https://mingqi-75a2b.containers.snapdeploy.app/ （容器冷启动需等几秒再刷新）；Streamlit 复现版 https://labor-ai-agent-4k7w5pjajymvfsvwcdwkwd.streamlit.app/ ；源码 https://github.com/xieduo-ai/labor-ai-agent （Public / MIT / 65 次提交）。评审使用无需安装，现代浏览器直接访问即可；本地复现见仓库 README、.env.example 与 frontend/env.example。")
T([
    ["入口", "使用方式（操作路径）", "得到什么"],
    ["劳动者助手 /agent", "首页点「我是劳动者」→ 选择「快速问答」或「深度分析」→ 用口语描述情况并提交", "带法条原文引用的回答、右栏法规与类案；深度模式额外展示执行计划与工具时间线，可逐步核对「先查依据、再算金额」"],
    ["审合同 /review", "粘贴合同正文，或上传 txt / PDF / 合同照片 → 点开始审查", "SSE 逐条流式风险卡：风险等级、原文摘录、法条依据、修改建议；汇总区给出条款数、引用有效率、摘录逐字率，可导出 Markdown 报告"],
    ["赔偿计算器 /worker/calculator", "选择「解除 / 终止类」或「专项索赔类」情形 → 填月薪、工龄等参数", "计算明细与依据（如 3×8000×2 = ¥48,000，第87条）、三倍封顶等边界提示"],
])
P("补充：拍照或扫描件上传后，系统先把识别出的合同原文回显给用户核对，可改错字再重审；识别只负责「读字」，风险判定仍走同一条已评测的文本管线。各功能页实现细节见 §5。")

# ---- (2) ----
H2("（2）描述项目的亮点")
P("① 闭集引用把「防幻觉」从校验层移到结构层：候选条文先编号，模型只准按编号引用，后端反查原文并逐字比对摘录。实测引用有效率 100%（44/44，0 条越界、0 条依据不足）、摘录逐字率 97.7%（1 条不符被自动标出而非静默放过）。")
P("② 用输出契约修复漏检：同一条款多问题由单对象改为 issues[] 数组后，合同风险召回从 94.7% 提升到 100%——证明「漏检」有时不是模型能力不足，而是输出格式把答案挤掉了。")
P("③ 自建评测集与消融实验给出可证伪的结论：40 题口语化问答集 Recall@5 = 82.5%（33/40），3 份埋坑合同 19 个埋点全部召回（19/19），合规文本高误报 0；7 组消融测出重排贡献最大（纯向量 72.5% → 82.5%）、等权 RRF 反而有害（52.5%，低于纯向量），据此把融合权重定为 0.8/0.2。把「我知道它什么时候没用」写进文档，比只写「用了混合检索」更能证明工程判断。")
P("④ 确定性代码接管法律结论：试用期上限、试用期工资 80% 下限、经济补偿与赔偿金均由规则引擎与 src/compensation.py 计算，不由模型心算，避免同一问题两次答案漂移；视觉模型只负责转写，识别与判定解耦，新增模态不会让已评测的引用指标失效。")
P("⑤ 领域前置判定守住边界：越界问题在进入工具循环前短路，返回固定边界说明，不检索、不调工具、不生成类案、不编造法条引用；深度分析模式则把 plan_tasks → search_law → calc_compensation 的执行计划与工具时间线全部摊开，可被逐条核验。")
P("⑥ 面向两端的同一套引擎：劳动者端「劳动者助手」与企业端「审合同」共用同一法规库、检索管线与计算引擎；首页全屏左右双栏、明暗聚焦交互，把「你是哪一端」变成可感知的选择动作。")
P("⑦ 工程与交付可信：9 个接口 SSE 流式、65 次完整 Git 提交、两个独立 Railway 项目 + 单进程备用镜像保障国内可访问；主动公开已知局限与两起线上事故（requirements 漏依赖、引用率除零）复盘。详见 §7 创新点说明。")

# ---- (3) ----
H2("（3）AI测试技术落地使用情况概述")
P("项目的 AI 能力不是「接一个模型 API」即止，而是配套了可复现的测试体系：先讲方法再报数字，评测集、消融脚本、埋点合同、端到端用例与线上缺陷复盘全部落在仓库中，评审可直接运行核验。")
T([
    ["测试手段", "数据与可复现脚本", "落地结果"],
    ["口语化问答评测", "自建 40 题口语化问题集；python eval/run_eval.py eval/qa_set.hard.jsonl", "Recall@5 = 82.5%（33/40）；如实说明一题 2.5 个百分点、样本量存在噪声"],
    ["分层消融实验", "python eval/ablate.py，7 组对照逐层拆解检索管线", "重排是主力（72.5%→82.5%）；等权 RRF 52.5% 反而低于纯向量；加权 0.8/0.2 为当前线上配置"],
    ["合同埋点评测", "3 份埋坑合同、19 个埋点，data/contracts/", "19/19 全部召回；合规文本高误报 0"],
    ["引用可核验性自动校验", "闭集编号反查 + quote 归一化逐字比对，输出 exists / quote_ok 标记", "引用有效率 100%（44/44）、摘录逐字率 97.7%，不符自动标红；零引用返回空值而非满分"],
    ["端到端线上用例", "两年期正文合同、三年期照片合同、双模式同一提问", "3条款/3高风险 与 3条款/1高风险 对照，证明「该判无风险时不硬找风险」"],
    ["线上缺陷复盘", "真实部署事故与视觉模型偶发 500（code 50507）连测", "定位依赖清单、引用率除零、SSE 60s 请求上限三类问题，修复与结论写入提交历史"],
])
P("所有脚本与样例见仓库 eval/、data/contracts/ 及本文档附录B；完整方法论、指标表与已知局限见 §4.6、§6.1～6.4。本文不含估算值。")

# ---- (4) ----
H2("（4）描述项目中涉及的关键技术")
P("知识库与切分：14 部法规原文按「第X条」切分为 678 条，保留法律名、章、条号元数据（src/ingest.py）；法条本身是最小完整语义单元，避免固定长度切分把「试用期不得超过…」与例外情况劈开。")
P("检索管线：查询扩展（口语→术语映射）→ bge-m3 向量召回与 jieba BM25 召回双路并行 → 加权 RRF（0.8/0.2）融合 → bge-reranker-v2-m3 重排 → top_k=6 候选（src/retrieve.py）；合同条款另有独立的 REVIEW_QUERY_HINTS 映射，避免污染口语评测集。")
P("可控生成：json_mode 强制结构化输出、闭集引用、issues[] 多问题拆分、资料不足拒答、单条 JSON 解析失败兜底（src/qa.py、src/review.py）；提示词把高/中/低/无四级判定口径量化并写死禁止项（附录A）。")
P("Agent 与工具：原生 Function Calling，5 个工具接真实法条库、确定性规则引擎、审查管线与文书生成；模型自主规划 plan_tasks，MAX_ROUNDS=5 上限，工具结果由确定性代码给出、路径可复现（src/tools.py、api/agent.py）。")
P("服务与前端：FastAPI 单入口 9 个接口 + SSE 流式编排（main.py、api/review_stream.py、api/agent.py）；Next.js App Router + TypeScript，4 个功能页 + 1 个重定向页 + 10 个可复用组件，前端只做流式呈现、不参与法律判定。")
P("部署与工程：Dockerfile + Railway 两个独立项目（前后端各 1/1 service），GitHub push 自动构建；serve_all.py 单进程备用镜像同源托管前端与 /api/*，用于国内网络对 Railway 边缘不可达时的评审访问兜底；密钥经平台环境变量注入，不进入公开仓库（§6.5、附录C）。")

# ---- (5) ----
H2("（5）项目相关的图片/照片")
P("本文档共 15 张图片，全部取自改版后的线上真实运行环境，非渲染图或生成图。站内页面截图的导航栏均为 4 项「首页 / 劳动者助手 / 审合同 / 赔偿计算器」；图3（本地评测终端）与图15（Railway 控制台）非站内页面，不含导航。涉及金额、条号的数字与 §6.3 测试用例一致，便于对照核验。")
T([
    ["图号", "内容", "证明什么"],
    ["图1", "GitHub 开源仓库首页", "Public / MIT / 65 次完整提交、README 团队信息"],
    ["图2", "审查输出的闭集引用风险卡", "法条原文摘录、逐字核验、修改建议"],
    ["图3", "python eval/ablate.py 运行结果", "7 组消融实验可复现"],
    ["图4", "首页全屏左右双栏", "劳动者端 / 企业端双主线"],
    ["图5", "首页明暗聚焦交互", "交互模式创新"],
    ["图6", "首页典型劳动争议案例区", "32 条可核验案例、按争议类型分级筛选"],
    ["图7", "/review 流式逐条审查进行中", "SSE 逐条推送、进度可见"],
    ["图8", "劳动者助手页三栏结构化布局", "单入口双模式、类案侧栏"],
    ["图9", "快速问答模式结论直出", "答案带引用与「⚠未核验」标注"],
    ["图10", "领域前置判定边界提示", "越界问题不检索 / 不调工具 / 不编造引用"],
    ["图11", "深度分析模式执行计划与工具时间线", "Agent 过程透明、可逐步核验"],
    ["图12", "赔偿金计算器：解除 / 终止类", "违法解除 2N，¥40,000"],
    ["图13", "赔偿金计算器：专项索赔类", "加班费追索，¥6,896.55，独立计算口径"],
    ["图14", "拍照识别回显与审查汇总区", "三年期合同判对、不误报；引用有效率 100%"],
    ["图15", "Railway 两个独立项目部署面板", "前后端各 1/1 service online"],
])

# ---- (6) ----
H2("（6）项目之前是否发表过或获奖，请说明")
P("以下按团队截至提交日的实际情况如实填写：")
P("学术论文 / 期刊 / 会议发表：截至提交日未发表。")
P("其他赛事参赛或获奖：截至提交日未在其他赛事参赛或获奖，本项目为首次参赛。")
P("开源与公开情况：已在 GitHub 公开（https://github.com/xieduo-ai/labor-ai-agent ，MIT License），并部署了可公开访问的在线 Demo。这属于公开开源与参赛演示，不属于发表或获奖。")
P("已上线产品 / 商业授权：未商业化、未授权第三方使用；在线 Demo 仅作参赛演示，不对外提供商业服务。")

# ---- (7) ----
H2("（7）若项目是在其他项目基础上优化，请说明优化部分")
P("是——基于本人早期开发的 Streamlit 单页原型（同一作者、同一仓库的 app.py，2026 年 10 月起开发）做 Web 化重构，非基于第三方项目或他人代码。把「原型重构」如实写成答案而非答「否」：一是 Git 历史本来就摆在那里，二是从单页原型到前后端分离 + SSE + 多模态 + Agent 的演进过程，本身就是工程演进可追溯的证据。")
T([
    ["项", "说明", "依据 / 位置"],
    ["重构范围", "前端由 Streamlit 换为 Next.js App Router；新增 FastAPI 后端与 SSE 流式接口；新增多模态识别、真 Function Calling Agent、赔偿计算服务；补齐 Dockerfile、环境变量模板、评测集与文档", "Git 历史、frontend/、main.py"],
    ["保留部分", "src/ 下的检索管线、闭集引用、合同审查逻辑与评测集沿用原型，因此 §6 的评测数字仍然有效；Streamlit 版继续保留在仓库中，专门用于评测复现", "src/、app.py、eval/"],
    ["第三方依赖", "均为公开开源组件（FastAPI、Next.js、pdfplumber、rank-bm25、jieba、openai SDK 等）；模型经 API 调用，业务代码不写死模型名", "requirements.txt、frontend/package.json"],
    ["语料来源", "公开发布的法律法规文本，按条切分后自建索引", "data/raw/、src/ingest.py"],
])
P("本轮迭代优化部分：上一版文档（版本日 2026-11-09，对应仓库第 53 次提交）之后，在同一仓库 xieduo-ai/labor-ai-agent 上继续完成 9 次增量提交；从 53 次到当前 65 次共 12 次提交、累计 28 个文件 +3805 / −675 行。以下按性质列出，提交号可逐条核验：")
T([
    ["方向", "提交", "优化内容"],
    ["入口与命名", "30e39c8 / 2b77117 / 8a634e2", "劳动者端由「智能助手」改名「劳动者助手」，与首页「我是劳动者」逐字呼应；「劳动法问答」合并进 /agent 单入口形成深度分析 / 快速问答双模式；删除首页重复引导区"],
    ["领域边界", "01d496b", "新增 src/domain_guard.py 领域前置判定，越界短路不检索 / 不调工具 / 不编造引用；右栏资料随问题更新、类案移入右栏"],
    ["案例与引用", "80d9056", "32 条可核验案例入库 + 分级筛选；后端引用白名单杜绝候选外条号"],
    ["界面结构化", "0da2280 / 21fde74", "劳动者助手页改三栏结构化布局、回答按「得理法搜式」排版；落实教师建议：审查后果栏、计算器情形扩容与明细、首页案例区、能力边界、Agent 骨架屏、回答卡片化"],
    ["部署冗余", "4e37668", "单进程备用镜像 serve_all.py，同源托管前后端，应对 Railway 边缘网络不可达"],
    ["缺陷修复", "c5e9c68 / 4dbcffe", "RichText 支持 Markdown 表格；线上域名拼写 mingqi → minqi（团队名「明契」拼音）修正"],
])
P("边界说明：本轮优化未改动 src/ 下的检索管线、闭集引用与合同审查核心逻辑，因此 §6 的评测数字（Recall@5 82.5%、合同召回 19/19、引用有效率 100%、摘录逐字率 97.7%）仍然有效。优化集中在交互层、领域边界、案例数据与部署可达性，属于对既有原型的能力扩展而非替换。")

P("以下为完整技术详述（原技术文档全文，共八章与三个附录），供评审进一步核验技术细节、评测数据与部署方式。")
put(deepcopy(TPL_PAGEBREAK), "para")

doc.save(str(DST))
print("已生成:", DST)
print("插入统计:", inserted)
print("段落数:", len(doc.paragraphs), "表格数:", len(doc.tables), "图片数:", len(doc.inline_shapes))
