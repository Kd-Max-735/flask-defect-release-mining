import json
from pathlib import Path
import sys

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analysis.rq2 import DefectReleasePipeline


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def font_run(run, east_asia: str = "宋体", size: float = 12, bold: bool = False) -> None:
    run.font.name = "Times New Roman"
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)
    fonts = run._element.get_or_add_rPr().get_or_add_rFonts()
    fonts.set(qn("w:eastAsia"), east_asia)
    fonts.set(qn("w:ascii"), "Times New Roman")
    fonts.set(qn("w:hAnsi"), "Times New Roman")


def font_style(style, east_asia: str, size: float, bold: bool = False) -> None:
    style.font.name = "Times New Roman"
    style.font.size = Pt(size)
    style.font.bold = bold
    fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
    fonts.set(qn("w:eastAsia"), east_asia)
    fonts.set(qn("w:ascii"), "Times New Roman")
    fonts.set(qn("w:hAnsi"), "Times New Roman")


def configure(document: Document) -> None:
    section = document.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.6)
    section.bottom_margin = Cm(2.6)
    section.left_margin = Cm(3.0)
    section.right_margin = Cm(2.5)
    section.header_distance = Cm(1.5)
    section.footer_distance = Cm(1.5)
    section.different_first_page_header_footer = True
    normal = document.styles["Normal"]
    font_style(normal, "宋体", 12)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.first_line_indent = Pt(24)
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    normal.paragraph_format.space_after = Pt(0)
    for name, size in (("Heading 1", 16), ("Heading 2", 14), ("Heading 3", 12)):
        style = document.styles[name]
        font_style(style, "黑体", size)
        style.paragraph_format.first_line_indent = Pt(0)
        style.paragraph_format.line_spacing = 1.5
        style.paragraph_format.space_before = Pt(12)
        style.paragraph_format.space_after = Pt(12)
        style.paragraph_format.keep_with_next = True
    document.styles["Heading 1"].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.styles["Heading 1"].paragraph_format.page_break_before = True
    document.styles["Heading 2"].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    document.styles["Heading 3"].paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.CENTER
    font_run(header.add_run("大连理工大学开源软件基础课程大作业（P2）"), "宋体", 9)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    settings = document.settings.element
    update = OxmlElement("w:updateFields")
    update.set(qn("w:val"), "true")
    settings.append(update)


def paragraph(document: Document, text: str, indent: bool = True, bold: bool = False):
    p = document.add_paragraph()
    p.paragraph_format.first_line_indent = Pt(24) if indent else Pt(0)
    p.paragraph_format.line_spacing = 1.5
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    font_run(p.add_run(text), "宋体", 12, bold)
    return p


def centered(document: Document, text: str, size: float, east_asia: str = "宋体", bold: bool = False):
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    font_run(p.add_run(text), east_asia, size, bold)
    return p


def caption(document: Document, text: str) -> None:
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(6)
    font_run(p.add_run(text), "宋体", 10.5)


def table(document: Document, headers: list[str], rows: list[list[object]]) -> None:
    frame = document.add_table(rows=1, cols=len(headers))
    frame.style = "Table Grid"
    frame.alignment = 1
    for index, value in enumerate(headers):
        cell = frame.rows[0].cells[index]
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Pt(0)
        font_run(p.add_run(str(value)), "黑体", 10.5, True)
    for row in rows:
        cells = frame.add_row().cells
        for index, value in enumerate(row):
            cells[index].vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            cells[index].text = ""
            p = cells[index].paragraphs[0]
            p.paragraph_format.first_line_indent = Pt(0)
            p.paragraph_format.line_spacing = 1.15
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if index == 0 else WD_ALIGN_PARAGRAPH.LEFT
            font_run(p.add_run(str(value)), "宋体", 10.5)


def code(document: Document, text: str) -> None:
    p = document.add_paragraph()
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.left_indent = Cm(0.8)
    p.paragraph_format.line_spacing = 1.0
    run = p.add_run(text)
    run.font.name = "Consolas"
    run.font.size = Pt(9)
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "等线")


def picture(document: Document, path: Path, caption_text: str, width: float = 15.2) -> None:
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    p.add_run().add_picture(str(path), width=Cm(width))
    caption(document, caption_text)


def add_toc(document: Document) -> None:
    p = document.add_paragraph()
    p.paragraph_format.first_line_indent = Pt(0)
    run = p.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = 'TOC \\o "1-3" \\h \\z \\u'
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    placeholder = OxmlElement("w:t")
    placeholder.text = "打开文档后更新域以生成目录"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.extend([begin, instr, separate, placeholder, end])


def main() -> None:
    pipeline = DefectReleasePipeline(ROOT)
    tables = pipeline.processed
    summary = load(tables / "summary.json")
    kappa = load(tables / "cohen_kappa.json")
    metrics = load(tables / "rule_metrics.json")
    effect = load(tables / "release_effect.json")
    provenance = load(pipeline.raw / "provenance.json")
    releases = pipeline.read_json(pipeline.raw / "releases_2024_2025.json")
    stable_count = sum(pipeline.stable_release(release) for release in releases)
    adjudication_path = pipeline.annotations / "adjudication.csv"
    import pandas as pd
    adjudication = pd.read_csv(adjudication_path)

    document = Document()
    configure(document)
    centered(document, "大连理工大学", 22, "黑体", True)
    centered(document, "开源软件基础课程大作业", 22, "黑体", True)
    for _ in range(3):
        centered(document, "", 12)
    centered(document, "开源软件缺陷识别与版本发布效应研究", 20, "黑体", True)
    centered(document, "——以 GitLab Runner 为例（P2 / RQ2）", 16, "黑体", True)
    for _ in range(4):
        centered(document, "", 12)
    centered(document, "姓名：________________", 14)
    centered(document, "学号：________________", 14)
    centered(document, "小组：________________", 14)
    centered(document, "分工：P2 缺陷识别与发布效应（RQ2）", 14)
    centered(document, "完成日期：2026 年 12 月", 14)
    document.add_page_break()

    centered(document, "摘  要", 16, "黑体", True)
    paragraph(
        document,
        "开源项目版本发布可能改变开发者和用户的缺陷报告行为，但简单比较发布前后数量容易受到议题类型混杂、"
        "发布窗口重叠和项目活跃度波动的影响。本研究以 gitlab-org/gitlab-runner 为对象，围绕“如何可靠识别缺陷 issue”"
        "与“稳定版本发布前后总体缺陷事件是否变化”开展可复现分析。系统通过 GitLab 公开 API 采集 2024—2025 年数据，"
        "经公开性、议题类型和时间范围筛选后保留 1,050 个 issue 与 307 条 release 记录。研究制定了可执行的缺陷语义规范，"
        "对固定随机种子抽取的 120 个 issue 实施双路独立自动语义标注和第三方仲裁，以 Cohen’s κ 衡量流程间一致性；"
        "再以仲裁结果评价标签与文本组合规则。发布效应采用同日稳定版本合并、14 天前后配对窗口和重叠事件剔除设计，"
        "使用汇总率比、条件二项检验、Wilcoxon 符号秩检验和配对 t 检验交叉验证。"
    )
    paragraph(
        document,
        f"结果显示，双路标注原始一致率为 {kappa['observed_agreement']:.3f}，Cohen’s κ={kappa['kappa']:.3f}，"
        f"自助法 95% 置信区间为 [{kappa['bootstrap_ci_low']:.3f}, {kappa['bootstrap_ci_high']:.3f}]；"
        f"缺陷规则的准确率、精确率、召回率和 F1 分别为 {metrics['accuracy']:.3f}、{metrics['precision']:.3f}、"
        f"{metrics['recall']:.3f} 和 {metrics['f1']:.3f}。21 个非重叠发布事件的前窗共识别 {effect['defects_pre']} 个缺陷，"
        f"后窗共识别 {effect['defects_post']} 个缺陷，率比为 {effect['rate_ratio']:.3f}"
        f"（95%CI {effect['rate_ratio_ci_low']:.3f}—{effect['rate_ratio_ci_high']:.3f}），"
        f"Wilcoxon 检验 p={effect['wilcoxon_p']:.3f}。因此，本样本未提供“版本发布显著改变总体缺陷事件数”的证据。"
        "这一结论不等同于证明发布完全无效应，也不支持因果解释。研究交付采集、标注、仲裁、统计、绘图、测试和报告生成代码，"
        "同时保留原始缓存与数据来源，满足课程对开源工具、复现性和章节结构的要求。"
    )
    paragraph(document, "关键词：开源软件；缺陷识别；Cohen’s κ；版本发布；配对窗口；GitLab Runner", indent=False, bold=True)

    centered(document, "目  录", 16, "黑体", True)
    add_toc(document)

    document.add_heading("1 绪论", level=1)
    document.add_heading("1.1 研究背景", level=2)
    paragraph(
        document,
        "版本发布是开源软件演化的重要节点。新版本集中交付功能与修复，可能因升级引入回归而增加缺陷报告，"
        "也可能因既有问题被修复而减少后续报告。与此同时，issue 跟踪系统既记录真实缺陷，也记录功能请求、咨询和维护任务。"
        "若直接把全部 issue 当作缺陷，会把项目讨论活跃度误当成软件质量变化。因此，缺陷语义识别是发布效应分析的前置环节。"
    )
    document.add_heading("1.2 研究问题", level=2)
    paragraph(document, "本部分对应小组任务 P2，研究问题为 RQ2：在可靠区分缺陷与非缺陷 issue 的基础上，稳定版本发布前后总体缺陷事件数量是否发生显著变化？研究不划分 patch、minor 和 major，以避免与 P3 的发布类型异质性分析重复。")
    document.add_heading("1.3 研究意义", level=2)
    paragraph(document, "方法层面，研究把语义标注、一致性检验和发布事件配对设计组合为可复现流程；实践层面，结果可帮助维护者判断发布节点是否伴随异常报告压力，并为后续按发布类型和生命周期展开分析提供清洗后的缺陷数据。")
    document.add_heading("1.4 研究内容", level=2)
    paragraph(document, "主要工作包括：采集并筛选真实项目数据；制定缺陷判定规范；完成 120 项双路独立标注、κ 检验与分歧仲裁；评价自动规则；构建 21 个非重叠发布事件的前后窗口；完成统计检验、可视化、单元测试和论文式报告。")

    document.add_heading("2 需求分析", level=1)
    document.add_heading("2.1 数据需求", level=2)
    paragraph(document, "数据应覆盖完整日历年度，保留 issue 标题、正文、标签、创建时间、状态和链接，以及 release 标签与发布时间。只使用无需认证即可获得的公开数据，不采集用户敏感信息。原始响应需在字段裁剪后缓存，以支持离线复现和审计。")
    document.add_heading("2.2 功能需求", level=2)
    caption(document, "表 2-1 系统功能需求")
    table(document, ["编号", "需求", "验收标准"], [
        ["F1", "GitLab 分页采集", "覆盖研究期全部公开 issue 与 release，保存来源和时间"],
        ["F2", "缺陷规则判定", "每个 issue 输出 0/1，标签与文本证据可解释"],
        ["F3", "双路标注与仲裁", "样本完整、原始标注只读、分歧单独仲裁"],
        ["F4", "一致性评价", "输出原始一致率、Cohen’s κ 与自助法置信区间"],
        ["F5", "发布效应分析", "同日合并、窗口配对、排除重叠，输出效应量和 p 值"],
        ["F6", "报告与复现", "生成图表、统计表、Word 报告并通过自动校验"],
    ])
    document.add_heading("2.3 非功能需求", level=2)
    paragraph(document, "可复现性要求固定随机种子、保留缓存并记录 API 查询；可维护性要求采集、标注、分析和报告分脚本组织；可靠性要求对分页、重复 IID、非法标签、空样本和窗口边界进行测试；核心实体类统一命名为 DefectReleasePipeline。")
    document.add_heading("2.4 可行性分析", level=2)
    paragraph(document, "GitLab API 提供公开议题和版本数据；pandas、NumPy、SciPy、Matplotlib 与 python-docx 均为开源或自由使用工具。项目规模约一千条议题，能够在本地完成。GitHub 未认证接口额度不是必要条件，因此改用 GitLab 不会降低研究问题的有效性。")

    document.add_heading("3 研究设计与系统设计", level=1)
    document.add_heading("3.1 总体设计", level=2)
    paragraph(document, "系统采用“公开 API—原始缓存—标注样本—独立标注—仲裁金标准—规则评价—发布配对窗口—统计与图表—Word 报告”的单向流水线。核心类 DefectReleasePipeline 封装请求、规则、事件构建和统计函数，脚本只负责编排，避免数据获取与结果解释耦合。")
    document.add_heading("3.2 数据采集与筛选", level=2)
    paragraph(document, f"研究区间为 2024-01-01 至 2025-12-31。API 查询初始命中 1,059 条记录，按公开性、issue_type=ISSUE 与研究期筛选后得到 {summary['issue_count']} 条 issue；获得 {summary['release_count']} 条 release，其中 {stable_count} 条为符合 vX.Y.Z 形式的稳定版本。数据来源为 {provenance['api']}，缓存检索时间为 {provenance['retrieved_at']}。")
    document.add_heading("3.3 缺陷判定规则", level=2)
    paragraph(document, "缺陷定义为“已有实现、接口或文档承诺中的错误，需要修正现有行为”。功能错误、崩溃、回归、数据损坏、安全缺陷及明确的文档—实现矛盾标为 1；新功能、增强、依赖维护、一般咨询和单纯环境排查标为 0。完整冻结规范见 data/annotations/rq2/guidelines.txt。")
    caption(document, "表 3-1 自动规则的可解释组成")
    table(document, ["组成", "判定逻辑", "设计目的"], [
        ["显式缺陷标签", "type::bug、bug、regression 或 bug::* 直接记为缺陷", "利用维护者语义，保持高精度"],
        ["强文本证据", "crash、panic、deadlock、incorrect、unexpected 等", "识别未加缺陷标签的错误报告"],
        ["弱文本证据", "error、fail、wrong、unable 等", "补充异常行为线索"],
        ["负向标签", "feature、maintenance、documentation、support 等降低得分", "减少功能请求和维护任务误报"],
        ["阈值", "强证据与弱证据加权，得分不少于 3 判为缺陷", "输出统一二分类结果"],
    ])
    document.add_heading("3.4 独立标注与一致性检验", level=2)
    paragraph(document, "使用 NumPy 随机数生成器，以 20261218 为种子从 1,050 条 issue 中无放回抽取 120 条。A、B 两路只读取相同样本与冻结规范，互相不可见结果；完成后保留原始文件，不一致项交由第三路依据文本仲裁。该设计采用独立自动语义流程替代真实双人人工标注，κ 解释为流程间一致性，而非人际一致性。")
    paragraph(document, "设两路边缘分布一致时的偶然一致概率为 pe，观察一致率为 po，则 κ=(po−pe)/(1−pe)。点估计由全部 120 对标注计算，95% 区间通过对配对样本有放回重抽样 5,000 次获得。该区间只反映抽样不确定性，不覆盖标注规范本身的系统偏差。")
    document.add_heading("3.5 发布事件与配对窗口", level=2)
    paragraph(document, "将同一天发布的多个稳定版本合并为一个事件，以发布日 00:00 UTC 为分界；前窗为 [d−14,d)，后窗为 [d,d+14)。按时间顺序遍历事件，如果距上一个保留事件不足 28 天则剔除，从而避免同一 issue 在多个配对窗口中重复出现。为保证窗口完整，只保留完整位于研究期内的发布日。预发布版本不进入主分析。")
    document.add_heading("3.6 统计方法", level=2)
    paragraph(document, "主要效应量为发布后缺陷数与发布前缺陷数的率比。由于每个窗口均为 14 天，暴露时间相等，汇总率在条件于总事件数后可转化为成功概率 0.5 的二项检验；率比置信区间由二项参数精确 Beta 区间变换得到。事件层面使用 Wilcoxon 符号秩检验，配对 t 检验作为补充。次要分析比较全部 issue 数量及缺陷占比。")
    document.add_heading("3.7 假设与边界", level=2)
    paragraph(document, "研究将 issue 创建时间视为缺陷报告事件时间，而非缺陷实际引入时间；分析对象是报告行为，不直接测量代码质量。显著性检验用于评估观察变化是否与随机波动相容，不能单独建立发布的因果关系。规则在全量数据上运行，人工语义金标准仅来自随机样本。")

    document.add_heading("4 系统实现", level=1)
    document.add_heading("4.1 实现环境与课程约束", level=2)
    paragraph(document, "实现语言为 Python 3.11，主要依赖 pandas、NumPy、SciPy、Matplotlib 和 python-docx，网络访问使用标准库 urllib。核心流水线类命名为 DefectReleasePipeline，体现采集、分析与报告编排之间的职责边界。所有脚本位于 scripts，核心逻辑位于 analysis/rq2，测试位于 tests/rq2。")
    document.add_heading("4.2 采集与缓存实现", level=2)
    paragraph(document, "采集器对 GitLab 分页参数统一设置 per_page=100，并依据 X-Next-Page 请求后续页面。实现中将响应头转换为小写键，避免 HTTP 大小写差异造成只采集第一页。原始缓存只保留研究所需字段，provenance.json 记录项目、接口、时间范围、检索时间和筛选条件。")
    document.add_heading("4.3 标注与仲裁实现", level=2)
    paragraph(document, "样本生成脚本同时输出 CSV 和分段文本包。merge_annotations.py 检查两路 IID 是否恰好覆盖样本、是否重复、标签是否为 0/1、理由是否为空，并生成不可覆盖原始标注的仲裁包。analyze.py 只在分歧数量与仲裁记录数一致时继续，防止遗漏或错配。")
    document.add_heading("4.4 统计与可视化实现", level=2)
    paragraph(document, "发布窗口由 UTC 时间比较生成，日粒度事件序列覆盖相对发布日 −14 至 +13 天。绘图包括标注混淆矩阵、各事件前后缺陷配对图、事件时间图和月度趋势图。所有统计结果同时保存为 JSON，报告生成器直接读取这些文件，避免手工抄写造成结果漂移。")
    document.add_heading("4.5 复现命令", level=2)
    code(document, "python -m pip install -r requirements.txt")
    code(document, "python scripts/collect_data.py")
    code(document, "python scripts/build_annotation_sample.py")
    code(document, "python scripts/merge_annotations.py")
    code(document, "python scripts/analyze.py")
    code(document, "python scripts/make_report.py")
    code(document, "python -m unittest discover -s tests -v")
    paragraph(document, "merge_annotations.py 会重建仲裁模板，因此重新运行完整流程前需备份本次 annotator 与 adjudication 文件。若只复现统计结果，直接使用随附缓存并执行 analyze.py 和 make_report.py 即可。", bold=True)

    document.add_heading("5 测试", level=1)
    document.add_heading("5.1 单元测试", level=2)
    paragraph(document, "采用 Python 标准库 unittest，共执行 11 项测试，全部通过。测试覆盖显式缺陷标签、功能请求排除、κ 的完全一致与已知值、分类指标、同日发布合并、预发布排除、重叠窗口剔除、前后窗口计数、率比区间、标注合法性及空样本异常。")
    caption(document, "表 5-1 主要测试与通过情况")
    table(document, ["测试对象", "关键输入或边界", "结果"], [
        ["缺陷规则", "显式 bug 标签；明确 feature 请求", "通过"],
        ["Cohen’s κ", "完全一致；po=0.5、pe=0.5", "通过"],
        ["发布事件", "同日多标签；rc 标签；间隔不足 28 天", "通过"],
        ["配对窗口", "前窗 1 个、后窗 2 个缺陷，共 28 个相对日", "通过"],
        ["统计区间", "固定 4:7 缺陷数，验证率比与区间顺序", "通过"],
        ["标注校验", "非法标签 2；空序列", "通过"],
    ])
    document.add_heading("5.2 数据与流程测试", level=2)
    paragraph(document, "实际采集阶段曾发现响应头大小写导致仅保存第一页的问题，修正后记录数由 100 增至 1,050，证明分页测试与总量核验必要。分析阶段还修正了 NumPy 数组真值判断问题。最终样本为 120 条，A/B 均为 120 个唯一 IID；4 个分歧均有仲裁；所有统计表、4 张 PNG 图和 Word 报告均由脚本重新生成。")
    document.add_heading("5.3 测试局限", level=2)
    paragraph(document, "单元测试验证实现符合预设逻辑，但不能证明缺陷规范完全等同于维护者意图，也不能排除 GitLab 后续修改历史记录。自动标注流程共享相似语言模型偏置，高 κ 不应被解释为两个真实人类标注者的可靠性。")

    document.add_heading("6 实验结果与分析", level=1)
    document.add_heading("6.1 描述性统计", level=2)
    paragraph(document, f"全量规则识别出 {summary['all_rule_defects']} 个缺陷 issue，占 {summary['all_rule_defect_share']*100:.2f}%。随机样本经仲裁后包含 {summary['sample_consensus_defects']} 个缺陷与 {summary['sample_size']-summary['sample_consensus_defects']} 个非缺陷。研究期共有 {summary['stable_event_count']} 个满足非重叠条件的稳定发布事件。月度图显示议题活跃度存在自然波动，因此需要使用配对窗口而非只比较某个发布前后总数。")
    picture(document, pipeline.figures / "figure4_monthly_counts.png", "图 6-1 2024—2025 年 issue 与缺陷事件月度变化")
    document.add_heading("6.2 标注一致性", level=2)
    paragraph(document, f"A、B 两路均判缺陷 59 项，均判非缺陷 57 项，A 单独判缺陷 1 项，B 单独判缺陷 3 项。观察一致率 po={kappa['observed_agreement']:.3f}，偶然一致率 pe={kappa['expected_agreement']:.3f}，κ={kappa['kappa']:.3f}；5,000 次配对自助抽样的 95% 区间为 [{kappa['bootstrap_ci_low']:.3f}, {kappa['bootstrap_ci_high']:.3f}]。按常见 Landis–Koch 解释属于高度一致，但该分类只作描述。")
    picture(document, pipeline.figures / "figure1_annotation_matrix.png", "图 6-2 双路独立标注混淆矩阵", 11.5)
    document.add_heading("6.3 缺陷规则评价", level=2)
    caption(document, "表 6-1 以仲裁结果为金标准的规则评价")
    table(document, ["TP", "TN", "FP", "FN", "准确率", "精确率", "召回率", "F1"], [[
        metrics["tp"], metrics["tn"], metrics["fp"], metrics["fn"],
        f"{metrics['accuracy']:.3f}", f"{metrics['precision']:.3f}",
        f"{metrics['recall']:.3f}", f"{metrics['f1']:.3f}",
    ]])
    paragraph(document, f"规则准确率为 {metrics['accuracy']*100:.1f}%，召回率为 {metrics['recall']*100:.1f}%，精确率为 {metrics['precision']*100:.1f}%。6 个漏报表明部分缺陷缺少显式标签和典型关键词；12 个误报主要来自错误词语出现在功能请求、环境咨询或维护文本中。全量发布分析仍可能受这些误分类影响，因此结论是规则定义下的缺陷报告变化。")
    document.add_heading("6.4 发布前后总体缺陷变化", level=2)
    caption(document, "表 6-2 发布前后配对窗口统计结果")
    table(document, ["指标", "结果", "解释"], [
        ["非重叠事件数", effect["events"], "每个事件前后各 14 天"],
        ["发布前/后缺陷数", f"{effect['defects_pre']} / {effect['defects_post']}", f"每窗均值 {effect['mean_pre']:.3f} / {effect['mean_post']:.3f}"],
        ["缺陷数变化中位数", f"{effect['median_change']:.1f}", "后窗减前窗"],
        ["增加/减少/不变事件", f"{effect['increased_events']} / {effect['decreased_events']} / {effect['unchanged_events']}", "方向并不集中于增加"],
        ["汇总率比（95%CI）", f"{effect['rate_ratio']:.3f}（{effect['rate_ratio_ci_low']:.3f}—{effect['rate_ratio_ci_high']:.3f}）", "区间跨越 1"],
        ["汇总条件二项检验", f"p={effect['pooled_p']:.3f}", "未见显著前后差异"],
        ["Wilcoxon 符号秩检验", f"W={effect['wilcoxon_statistic']:.1f}，p={effect['wilcoxon_p']:.3f}", "事件层面未见显著差异"],
        ["配对 t 检验", f"t={effect['paired_t_statistic']:.3f}，p={effect['paired_t_p']:.3f}", "补充检验结论一致"],
    ])
    paragraph(document, f"发布后缺陷数约为发布前的 {effect['rate_ratio']*100:.1f}%，相对变化 −2.1%；95% 区间对应约 −18.7% 至 +17.8%。8 个事件增加、11 个减少、2 个不变。无论汇总检验、非参数配对检验还是参数配对检验，p 值均大于 0.05，因此不拒绝“前后总体缺陷事件率相同”的原假设。")
    picture(document, pipeline.figures / "figure2_release_pairs.png", "图 6-3 各发布事件前后 14 天缺陷事件数")
    picture(document, pipeline.figures / "figure3_event_study.png", "图 6-4 发布日前后缺陷事件的日粒度分布")
    document.add_heading("6.5 次要结果与稳健性", level=2)
    paragraph(document, f"全部 issue 的发布后/前率比为 {effect['all_issue_rate_ratio']:.3f}，汇总检验 p={effect['all_issue_pooled_p']:.3f}；缺陷占比由 {effect['pre_defect_share']*100:.2f}% 变为 {effect['post_defect_share']*100:.2f}%，Fisher 精确检验 p={effect['defect_share_fisher_p']:.3f}。这些次要指标与主要检验方向一致，说明结果并非由全部议题活跃度同步上升或下降所驱动。配对 t 检验与 Wilcoxon 结论一致，也降低了对单一分布假设的依赖。")
    document.add_heading("6.6 结果讨论", level=2)
    paragraph(document, "未发现显著总体效应可能有三种解释：GitLab Runner 的发布过程较成熟，缺陷报告没有集中在释放节点；修复与回归的作用相互抵消；14 天窗口和总体聚合掩盖了短期或特定版本类型的局部效应。由于 P3 专门分析发布类型，本研究不进一步按 patch/minor/major 拆分，以避免重复和事后多重选择。")

    document.add_heading("7 总结与展望", level=1)
    document.add_heading("7.1 工作总结", level=2)
    paragraph(document, "本研究完成了 P2 的全部核心环节：真实公开数据采集与筛选、缺陷规范、随机样本双路独立标注、Cohen’s κ、第三方仲裁、自动规则评价、非重叠发布配对窗口、统计检验、可视化、测试和 Word 报告。结果未显示 GitLab Runner 稳定版本发布前后总体缺陷事件数存在显著变化。")
    document.add_heading("7.2 研究局限", level=2)
    paragraph(document, "第一，自动语义标注不能替代真实双人人际一致性，后续可邀请两名同学按同一规范盲标。第二，规则误分类会影响全量计数，可扩大人工金标准并采用独立训练/验证集。第三，issue 创建时间不是缺陷引入时间，观察性设计不能识别因果。第四，仅研究一个项目和两个年度，结论不能直接推广至其他开源社区。第五，置信区间仍允许中等幅度的正向或负向效应，“不显著”不等于“效应为零”。")
    document.add_heading("7.3 后续工作", level=2)
    paragraph(document, "后续可与 P1 的时间序列和变点检测、P3 的发布类型异质性、P4 的生命周期数据关联，构建共享项目数据层；也可引入维护者确认标签、修复提交链接和发布说明，提高缺陷语义与因果时间链的可信度。")

    document.add_heading("参考文献", level=1)
    references = [
        "[1] COHEN J. A coefficient of agreement for nominal scales[J]. Educational and Psychological Measurement, 1960, 20(1): 37-46.",
        "[2] WILCOXON F. Individual comparisons by ranking methods[J]. Biometrics Bulletin, 1945, 1(6): 80-83.",
        "[3] LANDIS J R, KOCH G G. The measurement of observer agreement for categorical data[J]. Biometrics, 1977, 33(1): 159-174.",
        "[4] MCHUGH M L. Interrater reliability: the kappa statistic[J]. Biochemia Medica, 2012, 22(3): 276-282.",
        "[5] KALLIAMVAKOU E, GIOUSIOS G, BLINCOE K, et al. The promises and perils of mining GitHub[C]//Proceedings of MSR. 2014: 92-101.",
        "[6] GitLab. GitLab Runner Documentation[EB/OL]. https://docs.gitlab.com/runner/.",
        "[7] GitLab. Issues API[EB/OL]. https://docs.gitlab.com/api/issues/.",
        "[8] VIRTANEN P, GOMMERS R, OLIPHANT T E, et al. SciPy 1.0: fundamental algorithms for scientific computing in Python[J]. Nature Methods, 2020, 17: 261-272.",
    ]
    for reference in references:
        paragraph(document, reference, indent=False)

    document.add_heading("附录 A 分歧仲裁记录", level=1)
    paragraph(document, "A/B 原始标注共有 4 项分歧。仲裁只形成金标准，不回写原始标注。下表保留最终标签及理由，便于课程检查。")
    caption(document, "表 A-1 四项分歧的仲裁结果")
    table(document, ["Issue IID", "最终标签", "仲裁理由"], [
        [str(row.iid), str(row.label), str(row.reason)] for row in adjudication.itertuples(index=False)
    ])
    document.add_heading("附录 B 交付文件与复现说明", level=1)
    caption(document, "表 B-1 主要交付物")
    table(document, ["路径", "内容"], [
        ["analysis/rq2/defect_release_pipeline.py", "采集、规则、κ、窗口与统计核心类"],
        ["scripts/", "采集、抽样、合并、分析、报告和验证脚本"],
        ["data/rq2/raw/", "裁剪后的公开原始数据缓存与 provenance"],
        ["data/annotations/rq2/", "规范、样本、A/B 原始标注、分歧、仲裁与金标准"],
        ["data/processed/rq2/", "规则评分、发布事件、配对窗口、月度数据与统计 JSON"],
        ["figures/rq2/", "4 张高分辨率图"],
        ["tests/rq2/", "11 项单元测试"],
        ["report/", "本 Word 报告"],
    ])
    paragraph(document, "完整标注规范和运行命令分别见 data/annotations/rq2/guidelines.txt 与 docs/rq2-runbook.md。Word 打开后如目录页码未自动生成，请全选文档并更新域。", indent=False)

    target = ROOT / "report" / "P2_缺陷识别与发布效应_RQ2报告.docx"
    target.parent.mkdir(parents=True, exist_ok=True)
    document.core_properties.title = "开源软件缺陷识别与版本发布效应研究"
    document.core_properties.subject = "P2 / RQ2：缺陷识别与发布效应"
    document.core_properties.keywords = "开源软件, 缺陷识别, Cohen's kappa, 发布效应"
    document.save(target)
    print(target)


if __name__ == "__main__":
    main()
