"""
The report as an A4 PDF, in the reader's skin, attached to every report email.

Page one opens with the AI summary, then the headline, comparisons and
charts; page two is the category pie and every category and subcategory; and on monthly reports page three the budgets and
goal. reportlab is pure Python, so this needs nothing installed beyond the
package itself. Emoji are left out because the embedded faces have none.
"""

from __future__ import annotations

import io
from functools import lru_cache

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from src.finance.money import format_minor_units
from src.finance.reports import FinanceReport
from src.notify import charts
from src.notify.render import comparisons, money
from src.notify.skins import FONT_DIR, Skin

MARGIN = 18 * mm
CONTENT_WIDTH = A4[0] - 2 * MARGIN


@lru_cache(maxsize=None)
def _register(filename: str) -> str:
    """Register a TrueType face once per process; returns its reportlab name."""
    name = filename.removesuffix(".ttf")
    pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / filename)))
    return name


class _Styles:
    def __init__(self, skin: Skin):
        f = skin.fonts
        self.display = _register(f.display)
        self.body = _register(f.body)
        self.body_bold = _register(f.body_bold)
        self.data = _register(f.data)
        self.data_bold = _register(f.data_bold)
        c = lambda token: colors.HexColor(skin[token])  # noqa: E731
        self.c = c

        self.title = ParagraphStyle("title", fontName=self.display, fontSize=24, leading=30, textColor=c("text"))
        self.label = ParagraphStyle("label", fontName=self.data, fontSize=7.5, leading=11, textColor=c("muted"))
        self.big = ParagraphStyle("big", fontName=self.display, fontSize=30, leading=36, textColor=c("text"))
        self.body_style = ParagraphStyle("body", fontName=self.body, fontSize=10.5, leading=16, textColor=c("text"))
        self.small = ParagraphStyle("small", fontName=self.body, fontSize=8, leading=12, textColor=c("faint"))
        self.cell = ParagraphStyle("cell", fontName=self.body, fontSize=9.5, leading=13, textColor=c("text"))
        self.num = ParagraphStyle("num", fontName=self.data, fontSize=9, leading=13, textColor=c("text"), alignment=TA_RIGHT)
        self.num_muted = ParagraphStyle("nummuted", parent=self.num, textColor=c("muted"))


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _image(png: bytes, width: float) -> Image:
    image = Image(io.BytesIO(png))
    ratio = image.imageHeight / image.imageWidth
    image.drawWidth = width
    image.drawHeight = width * ratio
    return image


def _table(rows, widths, skin: Skin, st: _Styles, header: bool = True) -> Table:
    table = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    commands = [
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, st.c("line")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]
    if header:
        commands.append(("LINEBELOW", (0, 0), (-1, 0), 0.8, st.c("line-strong")))
    table.setStyle(TableStyle(commands))
    return table


def _label(skin: Skin, st: _Styles, text: str) -> Paragraph:
    return Paragraph(_escape(skin.label(text)), st.label)


def render_pdf(report: FinanceReport, skin: Skin, test: bool = False) -> bytes:
    st = _Styles(skin)
    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN,
        rightMargin=MARGIN,
        topMargin=MARGIN + 6 * mm,
        bottomMargin=MARGIN,
        title=f"Kairos {report.title.lower()} {report.period_label}",
        author="Kairos",
    )

    def decorate(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFillColor(st.c("bg"))
        canvas.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)
        if not skin.rounded:
            canvas.setFillColor(st.c("accent"))
            canvas.rect(0, A4[1] - 3, A4[0], 3, stroke=0, fill=1)
        canvas.setFont(st.display, 9)
        canvas.setFillColor(st.c("accent"))
        canvas.drawString(MARGIN, A4[1] - MARGIN + 2, "KAIROS" if skin.is_edgerunner else "kairos")
        canvas.setFont(st.data, 7.5)
        canvas.setFillColor(st.c("muted"))
        canvas.drawRightString(A4[0] - MARGIN, A4[1] - MARGIN + 2, f"{report.title} · {report.period_label}")
        canvas.drawRightString(A4[0] - MARGIN, MARGIN - 8 * mm, f"page {doc.page}")
        canvas.restoreState()

    story: list = []

    # --- Page 1: summary
    story += [Paragraph(_escape(report.period_label), st.title), Spacer(0, 4)]
    if test:
        story += [Paragraph("Test send", ParagraphStyle("t", parent=st.label, textColor=st.c("pace-warn"))), Spacer(0, 4)]
    if report.summary:
        lead = Table([[Paragraph(_escape(report.summary), ParagraphStyle("lead", parent=st.body_style, fontSize=12, leading=18))]],
                     colWidths=[CONTENT_WIDTH])
        lead.setStyle(
            TableStyle(
                [
                    ("LINEBEFORE", (0, 0), (0, -1), 2.5, st.c("accent")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 12),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]
            )
        )
        story += [Spacer(0, 6), lead]
    story += [Spacer(0, 12), _label(skin, st, "spent"), Paragraph(_escape(money(report, report.total_expense_minor)), st.big)]
    for index, (text, change) in enumerate(comparisons(report)):
        tone = "muted" if not change else ("pace-over" if change > 0 else "pace-good")
        # The embedded faces have no triangle glyphs; a sign reads the same.
        text = text.replace("▲ ", "+").replace("▼ ", "-")
        story.append(Paragraph(_escape(text), ParagraphStyle(f"chg{index}", parent=st.num, alignment=0, textColor=st.c(tone))))
    story.append(Spacer(0, 12))

    stats = [
        ("income", money(report, report.total_income_minor)),
        ("net", money(report, report.net_minor)),
        ("transactions", str(report.transaction_count)),
        ("per day", money(report, report.average_daily_expense_minor)),
        (report.previous_label, money(report, report.previous_expense_minor)),
    ]
    if report.average_week_expense_minor is not None:
        stats.append((f"{report.average_weeks}-week average", money(report, report.average_week_expense_minor)))
    stat_rows = []
    for index in range(0, len(stats), 4):
        chunk = stats[index : index + 4] + [("", "")] * (4 - len(stats[index : index + 4]))
        stat_rows.append([_label(skin, st, name) if name else "" for name, _ in chunk])
        stat_rows.append([Paragraph(_escape(v), ParagraphStyle("sv", parent=st.num, alignment=0)) if v else "" for _, v in chunk])
    stat_table = Table(stat_rows, colWidths=[CONTENT_WIDTH / 4] * 4)
    stat_table.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, 0), (-1, 0), 0.6, st.c("line")),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story += [stat_table, Spacer(0, 16)]

    if report.is_empty:
        story.append(Paragraph("No spending was recorded for this period.", st.body_style))
    else:
        story += [_label(skin, st, "by day"), Spacer(0, 4), _image(charts.daily_chart(report, skin), CONTENT_WIDTH), Spacer(0, 12)]
        if report.kind == "monthly":
            story += [
                _label(skin, st, f"running total vs {report.previous_label}"),
                Spacer(0, 4),
                _image(charts.cumulative_chart(report, skin), CONTENT_WIDTH),
                Spacer(0, 12),
            ]

    # --- Page 2: every category and subcategory
    if report.all_categories:
        story += [PageBreak(), Paragraph("Where it went", st.title), Spacer(0, 10)]
        story += [_image(charts.pie_chart(report, skin), CONTENT_WIDTH), Spacer(0, 14)]

        rows = [[_label(skin, st, "category"), _label(skin, st, "share"), _label(skin, st, "txns"), _label(skin, st, "spent")]]
        for line in report.all_categories:
            rows.append(
                [
                    Paragraph(_escape(charts.strip_emoji(line.name)), st.cell),
                    Paragraph(f"{line.share_percent}%", st.num_muted),
                    Paragraph(str(line.transaction_count), st.num_muted),
                    Paragraph(format_minor_units(line.expense_minor), st.num),
                ]
            )
        story += [_table(rows, [CONTENT_WIDTH * 0.52, CONTENT_WIDTH * 0.14, CONTENT_WIDTH * 0.12, CONTENT_WIDTH * 0.22], skin, st), Spacer(0, 18)]

        story += [_label(skin, st, "by subcategory"), Spacer(0, 4)]
        rows = [[_label(skin, st, "category"), _label(skin, st, "subcategory"), _label(skin, st, "txns"), _label(skin, st, "spent")]]
        for line in report.subcategories:
            rows.append(
                [
                    Paragraph(_escape(charts.strip_emoji(line.category)), st.cell),
                    Paragraph(_escape(line.name or "—"), ParagraphStyle("sub", parent=st.cell, textColor=st.c("muted"))),
                    Paragraph(str(line.transaction_count), st.num_muted),
                    Paragraph(format_minor_units(line.expense_minor), st.num),
                ]
            )
        story.append(_table(rows, [CONTENT_WIDTH * 0.34, CONTENT_WIDTH * 0.34, CONTENT_WIDTH * 0.10, CONTENT_WIDTH * 0.22], skin, st))

    # --- Page 3 (monthly): budgets and goal
    if report.kind == "monthly" and (report.budgets or report.goal):
        story += [PageBreak(), Paragraph("Budgets and goal", st.title), Spacer(0, 10)]
        if report.budgets:
            rows = [[_label(skin, st, "category"), _label(skin, st, "spent"), _label(skin, st, "budget"), _label(skin, st, "used")]]
            styles = []
            for index, line in enumerate(report.budgets, start=1):
                tone = "pace-over" if line.over else ("pace-warn" if line.percent_used >= 85 else "pace-good")
                rows.append(
                    [
                        Paragraph(_escape(charts.strip_emoji(line.category)), st.cell),
                        Paragraph(format_minor_units(line.spent_minor), st.num),
                        Paragraph(format_minor_units(line.limit_minor), st.num_muted),
                        Paragraph(f"{line.percent_used}%", ParagraphStyle(f"b{index}", parent=st.num, textColor=st.c(tone))),
                    ]
                )
            table = _table(rows, [CONTENT_WIDTH * 0.46, CONTENT_WIDTH * 0.2, CONTENT_WIDTH * 0.2, CONTENT_WIDTH * 0.14], skin, st)
            if styles:
                table.setStyle(TableStyle(styles))
            story += [table, Spacer(0, 18)]
        if report.goal:
            goal = report.goal
            rows = [[_label(skin, st, "goal"), _label(skin, st, "target"), _label(skin, st, "actual")]]
            for name, target, actual in (
                ("Income", goal.target_income_minor, goal.actual_income_minor),
                ("Savings", goal.target_savings_minor, goal.actual_savings_minor),
            ):
                if target is None:
                    continue
                tone = "pace-good" if actual >= target else "pace-warn"
                rows.append(
                    [
                        Paragraph(name, st.cell),
                        Paragraph(format_minor_units(target), st.num_muted),
                        Paragraph(format_minor_units(actual), ParagraphStyle(f"g{name}", parent=st.num, textColor=st.c(tone))),
                    ]
                )
            story.append(_table(rows, [CONTENT_WIDTH * 0.5, CONTENT_WIDTH * 0.25, CONTENT_WIDTH * 0.25], skin, st))

    if report.analysis:
        marker = "//" if skin.is_edgerunner else "›"
        points = Table(
            [[Paragraph(marker, ParagraphStyle("m", parent=st.label, textColor=st.c("accent"), fontSize=10, leading=16)),
              Paragraph(_escape(point), st.body_style)] for point in report.analysis],
            colWidths=[8 * mm, CONTENT_WIDTH - 8 * mm],
        )
        points.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), st.c("surface-2")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story += [Spacer(0, 18), KeepTogether([_label(skin, st, "analysis"), Spacer(0, 4), points])]

    story += [
        Spacer(0, 18),
        Paragraph(
            "Every figure was calculated by your Kairos ledger. The summary and analysis are written by AI, "
            "which can only use those figures and an exact calculator. "
            f"Amounts are in {report.currency}.",
            st.small,
        ),
    ]

    document.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buffer.getvalue()


def pdf_filename(report: FinanceReport) -> str:
    if report.kind == "monthly":
        return f"kairos-{report.period_start:%Y-%m}.pdf"
    return f"kairos-week-{report.period_start:%Y-%m-%d}.pdf"
