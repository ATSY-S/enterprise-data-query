"""分析报告导出：问题 + SQL + 自动结论 + 图表 + 明细 → Word(.docx) / PDF。

图表由服务端根据结果数据绘制成 PNG 后嵌入，报告文件落在 output/reports，
并登记创建者，下载接口按归属鉴权。
"""
import re
from datetime import datetime
from pathlib import Path

from config import OUTPUT_DIR, REPORTS_DIR, CHARTS_DIR

CHART_DIR = CHARTS_DIR / 'report'
CHART_DIR.mkdir(parents=True, exist_ok=True)


def _safe(text: str, limit: int = 40) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', '_', (text or 'report').strip())
    return s[:limit] or 'report'


def _insights(question, columns, data):
    import insight_service
    return insight_service.generate_insights(columns, data, question)


def render_chart(columns: list[str], data: list[dict], path: Path) -> bool:
    """用 matplotlib 画柱状/折线图 PNG；失败不影响报告生成。"""
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        plt.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'Arial Unicode MS', 'DejaVu Sans']
        plt.rcParams['axes.unicode_minus'] = False
        import insight_service
        metrics, dims, time_col = insight_service._pick_cols(columns, data)
        if not metrics:
            return False
        measure = metrics[0]
        dim = time_col or (dims[0] if dims else columns[0])
        rows = [r for r in data if r.get(dim) is not None and isinstance(r.get(measure), (int, float))][:20]
        if not rows:
            return False
        labels = [str(r.get(dim))[:14] for r in rows]
        values = [r.get(measure) for r in rows]
        fig, ax = plt.subplots(figsize=(8, 4.2), dpi=140)
        if time_col:
            ax.plot(labels, values, marker='o', color='#2563eb', linewidth=2)
            ax.tick_params(axis='x', rotation=45)
        else:
            ax.bar(labels, values, color='#3b82f6')
            ax.tick_params(axis='x', rotation=35)
        from labels import label_of
        ax.set_ylabel(label_of(measure))
        ax.grid(axis='y', linestyle='--', alpha=.35)
        fig.tight_layout()
        fig.savefig(path)
        plt.close(fig)
        return True
    except Exception:
        return False


def _fmt_cell(v) -> str:
    if v is None:
        return '—'
    if isinstance(v, float):
        return f'{v:,.2f}'
    return str(v)


def build_docx(question: str, sql: str, columns: list[str], data: list[dict],
               insights: list[dict], chart_path: Path | None, out_path: Path) -> None:
    from docx import Document
    from docx.shared import Pt, Inches, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from labels import label_of

    doc = Document()
    style = doc.styles['Normal']
    style.font.name = 'Microsoft YaHei'
    style.font.size = Pt(10.5)
    title = doc.add_heading('数据分析报告', level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = doc.add_paragraph(f'生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}    数据来源：企业数据智能查询系统（模拟数据）')
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    doc.add_heading('一、分析问题', level=1)
    doc.add_paragraph(question or '（未填写）')

    doc.add_heading('二、生成的 SQL', level=1)
    sp = doc.add_paragraph()
    run = sp.add_run(sql or '（无）')
    run.font.name = 'Consolas'
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(0x1d, 0x4e, 0xd8)

    doc.add_heading('三、自动结论与洞察', level=1)
    insights = insights or _insights(question, columns, data)
    if insights:
        for it in insights:
            doc.add_paragraph(f'{it["title"]}：{it["text"]}', style='List Bullet')
    else:
        doc.add_paragraph('本次结果行数较少或缺少可对比维度，未生成额外结论。')

    doc.add_heading('四、图表', level=1)
    if chart_path and chart_path.exists():
        doc.add_picture(str(chart_path), width=Inches(6.0))
    else:
        doc.add_paragraph('本次结果不适合绘图（明细清单或空结果）。')

    doc.add_heading('五、明细数据', level=1)
    if columns and data:
        shown = data[:200]
        table = doc.add_table(rows=1, cols=len(columns))
        table.style = 'Light Grid Accent 1'
        for i, c in enumerate(columns):
            table.rows[0].cells[i].text = label_of(c)
        for row in shown:
            cells = table.add_row().cells
            for i, c in enumerate(columns):
                cells[i].text = _fmt_cell(row.get(c))
        if len(data) > len(shown):
            doc.add_paragraph(f'（仅展示前 {len(shown)} 行，共 {len(data)} 行，完整数据请导出 Excel）')
    else:
        doc.add_paragraph('无明细数据。')

    doc.add_paragraph('\n说明：本报告由企业数据智能查询系统自动生成，数据为本地模拟数据，仅用于教学演示。')
    doc.save(str(out_path))


def build_pdf(question: str, sql: str, columns: list[str], data: list[dict],
              insights: list[dict], chart_path: Path | None, out_path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)
    from labels import label_of

    try:
        pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
    except Exception:
        pass
    font = 'STSong-Light'
    styles = getSampleStyleSheet()
    title_st = ParagraphStyle('t', parent=styles['Title'], fontName=font, fontSize=20, leading=26)
    body = ParagraphStyle('b', parent=styles['Normal'], fontName=font, fontSize=10.5, leading=17)
    small = ParagraphStyle('s', parent=body, fontSize=8.5, leading=12, textColor=colors.HexColor('#475569'))
    h = ParagraphStyle('h', parent=body, fontSize=13, leading=20, spaceBefore=10, spaceAfter=4,
                       textColor=colors.HexColor('#1e40af'))

    def esc(t):
        return (str(t or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'))

    story = [Paragraph('数据分析报告', title_st),
             Paragraph(f'生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}　数据来源：企业数据智能查询系统（模拟数据）', small),
             Spacer(1, 4 * mm)]
    story.append(Paragraph('一、分析问题', h))
    story.append(Paragraph(esc(question) or '（未填写）', body))
    story.append(Paragraph('二、生成的 SQL', h))
    story.append(Paragraph('<font face="Courier" size="8" color="#1d4ed8">' + esc(sql) + '</font>', body))
    story.append(Paragraph('三、自动结论与洞察', h))
    insights = insights or _insights(question, columns, data)
    if insights:
        for it in insights:
            story.append(Paragraph('• ' + esc(it['title']) + '：' + esc(it['text']), body))
    else:
        story.append(Paragraph('本次结果行数较少或缺少可对比维度，未生成额外结论。', body))
    story.append(Paragraph('四、图表', h))
    if chart_path and chart_path.exists():
        try:
            story.append(Image(str(chart_path), width=160 * mm, height=84 * mm))
        except Exception:
            story.append(Paragraph('图表渲染失败。', body))
    else:
        story.append(Paragraph('本次结果不适合绘图（明细清单或空结果）。', body))
    story.append(Paragraph('五、明细数据', h))
    if columns and data:
        shown = data[:60]
        rows = [[Paragraph(esc(label_of(c)), small) for c in columns]]
        for row in shown:
            rows.append([Paragraph(esc(_fmt_cell(row.get(c)))[:60], small) for c in columns])
        width = min(175 * mm / max(len(columns), 1), 42 * mm)
        tbl = Table(rows, colWidths=[width] * len(columns), repeatRows=1)
        tbl.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e0ecff')),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cbd5e1')),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
        ]))
        story.append(tbl)
        if len(data) > len(shown):
            story.append(Paragraph(f'（仅展示前 {len(shown)} 行，共 {len(data)} 行，完整数据请导出 Excel）', small))
    else:
        story.append(Paragraph('无明细数据。', body))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph('说明：本报告由企业数据智能查询系统自动生成，数据为本地模拟数据，仅用于教学演示。', small))
    doc = SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm,
                            topMargin=16 * mm, bottomMargin=16 * mm, title='数据分析报告')
    doc.build(story)


def generate_report(question: str, sql: str, columns: list[str], data: list[dict],
                    fmt: str = 'docx', owner: str = '', insights: list[dict] | None = None) -> dict:
    fmt = (fmt or 'docx').lower()
    if fmt not in ('docx', 'pdf'):
        return {'success': False, 'message': '仅支持 docx 或 pdf 格式'}
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    stem = f'report_{ts}_{_safe(question)}'
    out_path = REPORTS_DIR / f'{stem}.{fmt}'
    chart_path = CHART_DIR / f'{stem}.png'
    try:
        data = data or []
        columns = columns or []
        insights = insights if insights is not None else _insights(question, columns, data)
        if data and columns:
            render_chart(columns, data, chart_path)
        else:
            chart_path = None
        if fmt == 'docx':
            build_docx(question, sql, columns, data, insights, chart_path, out_path)
        else:
            build_pdf(question, sql, columns, data, insights, chart_path, out_path)
        if owner:
            try:
                import store
                with store.conn() as c:
                    c.execute('''INSERT OR REPLACE INTO file_owners(path,username,kind,created_at)
                                 VALUES(?,?,?,?)''',
                              (str(out_path.resolve()), owner, 'report', store.now_iso()))
                    c.commit()
            except Exception:
                pass
        return {'success': True, 'path': str(out_path), 'filename': out_path.name,
                'format': fmt, 'insights': insights,
                'message': f'{fmt.upper()} 报告已生成'}
    except Exception as e:
        return {'success': False, 'message': f'报告生成失败：{e}'}
