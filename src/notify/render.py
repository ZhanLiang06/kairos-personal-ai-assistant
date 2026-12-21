"""
The report email: an HTML layout in the reader's skin, a plain-text twin, the
charts embedded as images and the PDF attached.

Email HTML is its own dialect. What this file does, and why:

- Layout is nested tables with inline styles. Gmail strips <style> blocks in
  many views and ignores flexbox and grid outright.
- Images are attached to the message and referenced as `cid:`; nothing is
  fetched from the web, so the report renders offline and tracks nothing.
- Bars are table cells with percentage widths, which every client draws.
- Fonts are stacks: the Kairos face first, system faces behind it, because
  most clients will not load web fonts. The charts carry the real faces.
- Dark skins declare `color-scheme`, so clients that auto-darken mail leave
  an already-dark design alone instead of inverting it.
- Everything that came from the user (category names, emoji) is escaped.
"""

from __future__ import annotations

from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr
from html import escape

from src.finance.money import format_minor_units
from src.finance.reports import BudgetLine, CategoryLine, FinanceReport, frontend_link
from src.notify import charts
from src.notify.skins import Skin

WIDTH = 600
INNER = 552  # WIDTH minus the 24px side padding


@dataclass(frozen=True)
class RenderedReport:
    subject: str
    html: str
    text: str
    images: dict[str, bytes]  # name -> PNG, referenced from the HTML


def money(report: FinanceReport, minor: int) -> str:
    return f"{report.currency} {format_minor_units(minor)}"


def subject_for(report: FinanceReport, test: bool = False) -> str:
    prefix = "[Test] " if test else ""
    if report.is_empty:
        return f"{prefix}Kairos {report.title.lower()} · {report.period_label}: no spending recorded"
    return (
        f"{prefix}Kairos {report.title.lower()} · {report.period_label}: "
        f"{money(report, report.total_expense_minor)} spent"
    )


def _change_phrase(change, against: str) -> str:
    if change == 0:
        return f"same as {against}"
    arrow = "▲" if change > 0 else "▼"
    return f"{arrow} {abs(change)}% vs {against}"


def comparisons(report: FinanceReport):
    """(text, change) for each comparison the report makes, most direct first."""
    items = []
    if report.expense_change_percent is not None:
        items.append((_change_phrase(report.expense_change_percent, report.previous_label), report.expense_change_percent))
    if report.average_change_percent is not None:
        against = f"your {report.average_weeks}-week average"
        items.append((_change_phrase(report.average_change_percent, against), report.average_change_percent))
    return items


def change_text(report: FinanceReport) -> str | None:
    """The comparison with the previous period, for subjects and previews."""
    items = comparisons(report)
    return items[0][0] if items and report.expense_change_percent is not None else None


def _change_color(change, skin: Skin) -> str:
    if change is None or change == 0:
        return skin["muted"]
    # Spending more is the warning direction; spending less is the good one.
    return skin["pace-over"] if change > 0 else skin["pace-good"]


def _budget_color(line: BudgetLine, skin: Skin) -> str:
    if line.over:
        return skin["pace-over"]
    if line.percent_used >= 85:
        return skin["pace-warn"]
    return skin["pace-good"]


# --- HTML pieces ----------------------------------------------------


class _Html:
    """Small helpers bound to one skin, so the layout below reads as layout."""

    def __init__(self, report: FinanceReport, skin: Skin):
        self.report = report
        self.skin = skin
        self.radius = "14px" if skin.rounded else "0"
        self.small_radius = "999px" if skin.rounded else "0"
        self.tracking = "0.14em" if skin.is_edgerunner else "0.08em"

    def font(self, kind: str) -> str:
        fonts = self.skin.fonts
        return {"display": fonts.css_display, "body": fonts.css_body, "data": fonts.css_data}[kind]

    def label(self, text: str, color: str | None = None) -> str:
        return (
            f'<div style="font-family:{self.font("data")};font-size:11px;line-height:16px;'
            f'letter-spacing:{self.tracking};text-transform:{"uppercase" if self.skin.is_edgerunner else "lowercase"};'
            f'color:{color or self.skin["muted"]};">{escape(self.skin.label(text))}</div>'
        )

    def section(self, inner: str, top: int = 24) -> str:
        return f'<tr><td style="padding:{top}px 24px 0 24px;">{inner}</td></tr>'

    def rule(self) -> str:
        return (
            f'<tr><td style="padding:24px 24px 0 24px;"><div style="height:1px;line-height:1px;'
            f'font-size:1px;background:{self.skin["line"]};">&nbsp;</div></td></tr>'
        )

    def bar(self, percent: float, color: str, height: int = 6) -> str:
        filled = max(0.0, min(100.0, percent))
        track = self.skin["line"]
        if filled <= 0:
            cells = f'<td style="background:{track};height:{height}px;line-height:{height}px;font-size:1px;">&nbsp;</td>'
        elif filled >= 100:
            cells = f'<td style="background:{color};height:{height}px;line-height:{height}px;font-size:1px;">&nbsp;</td>'
        else:
            cells = (
                f'<td width="{filled:.1f}%" style="background:{color};height:{height}px;line-height:{height}px;font-size:1px;">&nbsp;</td>'
                f'<td style="background:{track};height:{height}px;line-height:{height}px;font-size:1px;">&nbsp;</td>'
            )
        radius = f"border-radius:{height}px;overflow:hidden;" if self.skin.rounded else ""
        return (
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="border-collapse:separate;{radius}"><tr>{cells}</tr></table>'
        )


def _header(h: _Html) -> str:
    skin, report = h.skin, h.report
    brand = "KAIROS" if skin.is_edgerunner else "kairos"
    accent_rule = (
        f'<tr><td style="height:3px;line-height:3px;font-size:1px;background:{skin["accent"]};">&nbsp;</td></tr>'
        if not skin.rounded
        else ""
    )
    title = report.title.upper() if skin.is_edgerunner else report.title.lower()
    return (
        accent_rule
        + f'<tr><td style="padding:20px 24px 0 24px;">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
        f'<td style="font-family:{h.font("display")};font-size:15px;font-weight:700;letter-spacing:0.18em;color:{skin["accent"]};">{brand}</td>'
        f'<td align="right" style="font-family:{h.font("data")};font-size:11px;letter-spacing:{h.tracking};color:{skin["muted"]};">{escape(title)}</td>'
        f"</tr></table>"
        f'<div style="font-family:{h.font("display")};font-size:24px;line-height:30px;font-weight:700;color:{skin["text"]};padding-top:10px;">'
        f"{escape(report.period_label)}</div>"
        f"</td></tr>"
    )


def _headline(h: _Html) -> str:
    skin, report = h.skin, h.report
    pills = "".join(
        f'<span style="display:inline-block;margin:0 6px 6px 0;font-family:{h.font("data")};font-size:12px;line-height:18px;'
        f'padding:3px 10px;border:1px solid {_change_color(change, skin)};color:{_change_color(change, skin)};'
        f'border-radius:{h.small_radius};">{escape(text)}</span>'
        for text, change in comparisons(report)
    )
    stats = [
        ("income", money(report, report.total_income_minor)),
        ("transactions", str(report.transaction_count)),
        ("per day", money(report, report.average_daily_expense_minor)),
        (report.previous_label, money(report, report.previous_expense_minor)),
    ]
    if report.average_week_expense_minor is not None:
        stats.append((f"{report.average_weeks}-week average", money(report, report.average_week_expense_minor)))

    def cell(name: str, value: str) -> str:
        return (
            f'<td width="33%" valign="top" style="padding:12px 12px 12px 0;border-top:1px solid {skin["line"]};">'
            f"{h.label(name)}"
            f'<div style="font-family:{h.font("data")};font-size:14px;line-height:20px;color:{skin["text"]};'
            f'font-variant-numeric:tabular-nums;padding-top:2px;">{escape(value)}</div></td>'
        )

    rows = []
    for index in range(0, len(stats), 3):
        chunk = stats[index : index + 3]
        filler = '<td width="33%"></td>' * (3 - len(chunk))
        rows.append(f"<tr>{''.join(cell(name, value) for name, value in chunk)}{filler}</tr>")

    return h.section(
        h.label("spent")
        + f'<div style="font-family:{h.font("display")};font-size:38px;line-height:46px;font-weight:700;'
        f'color:{skin["text"]};font-variant-numeric:tabular-nums;">{escape(money(report, report.total_expense_minor))}</div>'
        + (f'<div style="padding:8px 0 10px 0;">{pills}</div>' if pills else '<div style="height:16px;"></div>')
        + f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{"".join(rows)}</table>',
        top=18,
    )


def _image(h: _Html, src: str, alt: str) -> str:
    border = f"border-radius:{h.radius};" if h.skin.rounded else ""
    return (
        f'<img src="{escape(src)}" width="{INNER}" alt="{escape(alt)}" '
        f'style="display:block;width:100%;max-width:{INNER}px;height:auto;border:0;{border}">'
    )


def _category_rows(h: _Html, lines: tuple[CategoryLine, ...]) -> str:
    skin, report = h.skin, h.report
    rows = []
    for line in lines:
        name = f"{line.emoji} {line.name}" if line.emoji else line.name
        noun = "txn" if line.transaction_count == 1 else "txns"
        rows.append(
            f"<tr>"
            f'<td style="padding:10px 0 4px 0;font-family:{h.font("body")};font-size:14px;color:{skin["text"]};">{escape(name)}</td>'
            f'<td align="right" width="150" style="padding:10px 0 4px 0;font-family:{h.font("data")};font-size:13px;color:{skin["text"]};'
            f'font-variant-numeric:tabular-nums;white-space:nowrap;">{escape(format_minor_units(line.expense_minor))}</td>'
            f"</tr><tr>"
            f'<td style="padding:0 0 2px 0;">{h.bar(float(line.share_percent), skin["accent"])}</td>'
            f'<td align="right" style="padding:0 0 2px 12px;font-family:{h.font("data")};font-size:11px;color:{skin["muted"]};white-space:nowrap;">'
            f"{line.share_percent}% · {line.transaction_count} {noun}</td>"
            f"</tr>"
        )
    return (
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{"".join(rows)}</table>'
        if rows
        else ""
    )


def _budget_rows(h: _Html) -> str:
    skin, report = h.skin, h.report
    rows = []
    for line in report.budgets:
        color = _budget_color(line, skin)
        name = f"{line.emoji} {line.category}" if line.emoji else line.category
        status = "over" if line.over else "used"
        rows.append(
            f"<tr>"
            f'<td style="padding:10px 0 4px 0;font-family:{h.font("body")};font-size:14px;color:{skin["text"]};">{escape(name)}</td>'
            f'<td align="right" width="150" style="padding:10px 0 4px 0;font-family:{h.font("data")};font-size:12px;color:{skin["muted"]};white-space:nowrap;'
            f'font-variant-numeric:tabular-nums;">{escape(format_minor_units(line.spent_minor))} / {escape(format_minor_units(line.limit_minor))}</td>'
            f"</tr><tr>"
            f'<td style="padding:0 0 2px 0;">{h.bar(float(line.percent_used), color)}</td>'
            f'<td align="right" style="padding:0 0 2px 12px;font-family:{h.font("data")};font-size:11px;color:{color};white-space:nowrap;">'
            f"{line.percent_used}% {status}</td>"
            f"</tr>"
        )
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{"".join(rows)}</table>'


def _goal_block(h: _Html) -> str:
    skin, report, goal = h.skin, h.report, h.report.goal
    if goal is None:
        return ""
    parts = []
    for name, target, actual in (
        ("income goal", goal.target_income_minor, goal.actual_income_minor),
        ("savings goal", goal.target_savings_minor, goal.actual_savings_minor),
    ):
        if target is None:
            continue
        met = actual >= target
        color = skin["pace-good"] if met else skin["pace-warn"]
        parts.append(
            f'<td width="50%" valign="top" style="padding:12px 12px 0 0;">{h.label(name)}'
            f'<div style="font-family:{h.font("data")};font-size:14px;color:{skin["text"]};padding-top:2px;font-variant-numeric:tabular-nums;">'
            f"{escape(money(report, actual))}</div>"
            f'<div style="font-family:{h.font("data")};font-size:11px;color:{color};">'
            f'{"met" if met else "short of"} {escape(format_minor_units(target))}</div></td>'
        )
    return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"><tr>{"".join(parts)}</tr></table>'


def _summary(h: _Html) -> str:
    skin, report = h.skin, h.report
    if not report.summary:
        return ""
    return h.section(
        f'<div style="font-family:{h.font("body")};font-size:16px;line-height:25px;color:{skin["text"]};'
        f'border-left:3px solid {skin["accent"]};padding:2px 0 2px 14px;">{escape(report.summary)}</div>',
        top=14,
    )


def _analysis(h: _Html) -> str:
    skin, report = h.skin, h.report
    if not report.analysis:
        return ""
    radius = f"border-radius:{h.radius};" if skin.rounded else ""
    marker = "›" if not skin.is_edgerunner else "//"
    rows = "".join(
        f'<tr><td valign="top" width="22" style="padding:4px 0;font-family:{h.font("data")};font-size:13px;line-height:22px;color:{skin["accent"]};">{marker}</td>'
        f'<td style="padding:4px 0;font-family:{h.font("body")};font-size:14px;line-height:22px;color:{skin["text"]};">{escape(point)}</td></tr>'
        for point in report.analysis
    )
    return h.section(
        h.label("analysis")
        + f'<div style="margin-top:8px;padding:12px 16px;background:{skin["surface-2"]};{radius}">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">{rows}</table></div>'
    )


def _button(h: _Html) -> str:
    skin = h.skin
    link = h.report.link
    if not link:
        return ""
    text = "OPEN IN KAIROS" if skin.is_edgerunner else "open in kairos"
    return h.section(
        f'<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
        f'<td style="background:{skin["accent"]};border-radius:{h.small_radius};">'
        f'<a href="{escape(link)}" style="display:inline-block;padding:11px 20px;font-family:{h.font("data")};font-size:13px;'
        f'letter-spacing:{h.tracking};color:{skin["accent-ink"]};text-decoration:none;font-weight:600;">{text} →</a>'
        f"</td></tr></table>"
    )


def _footer(h: _Html, has_pdf: bool) -> str:
    skin, report = h.skin, h.report
    settings_link = frontend_link("/finance#reports")
    turn_off = (
        f'<a href="{escape(settings_link)}" style="color:{skin["muted"]};text-decoration:underline;">turn these emails off</a>'
        if settings_link
        else "turn these emails off on the Finance page"
    )
    pdf_note = "The full report is attached as a PDF. " if has_pdf else ""
    return (
        f'<tr><td style="padding:28px 24px 24px 24px;font-family:{h.font("body")};font-size:12px;line-height:18px;color:{skin["faint"]};">'
        f"{pdf_note}Every figure here was calculated by your Kairos ledger. The summary and analysis "
        f"are written by AI, which can only use those figures and an exact calculator. You get this because {escape(report.kind)} reports are on, "
        f"{turn_off}.</td></tr>"
    )


def render_html(
    report: FinanceReport,
    skin: Skin,
    image_src: dict[str, str],
    has_pdf: bool = True,
    test: bool = False,
) -> str:
    """The email body. `image_src` maps chart names to `cid:...` (mail) or file paths (preview)."""
    h = _Html(report, skin)
    body: list[str] = [_header(h)]

    if test:
        body.append(
            h.section(
                f'<div style="font-family:{h.font("data")};font-size:12px;color:{skin["pace-warn"]};">'
                "Test send: this is what your scheduled report looks like.</div>",
                top=10,
            )
        )

    body.append(_summary(h))
    body.append(_headline(h))

    if report.is_empty:
        body.append(
            h.section(
                f'<div style="font-family:{h.font("body")};font-size:15px;color:{skin["muted"]};">'
                f"No spending was recorded for this {('week' if report.kind == 'weekly' else 'month')}.</div>"
            )
        )
    else:
        if "daily" in image_src:
            body.append(h.section(h.label("by day") + f'<div style="padding-top:8px;">{_image(h, image_src["daily"], "Spending by day")}</div>'))
        if "cumulative" in image_src:
            body.append(
                h.section(
                    h.label(f"running total vs {report.previous_label}")
                    + f'<div style="padding-top:8px;">{_image(h, image_src["cumulative"], "Running total compared with the previous period")}</div>'
                )
            )
        body.append(h.rule())
        pie = (
            f'<div style="padding:8px 0 4px 0;">{_image(h, image_src["pie"], "Share of spending by category")}</div>'
            if "pie" in image_src
            else ""
        )
        body.append(h.section(h.label("where it went") + pie + _category_rows(h, report.top_categories)))
        if report.budgets:
            body.append(h.rule())
            body.append(h.section(h.label("budgets") + _budget_rows(h)))
        if report.goal:
            body.append(h.section(_goal_block(h), top=8))

    body.append(_analysis(h))
    body.append(_button(h))
    body.append(_footer(h, has_pdf))

    scheme = "dark" if skin.is_dark else "light"
    border_radius = f"border-radius:{h.radius};" if skin.rounded else ""
    return (
        "<!DOCTYPE html>"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<meta name="color-scheme" content="{scheme}"><meta name="supported-color-schemes" content="{scheme}">'
        f"<title>{escape(subject_for(report, test))}</title></head>"
        f'<body style="margin:0;padding:0;background:{skin["bg"]};color-scheme:{scheme};">'
        # Preheader: the line inbox lists show under the subject.
        f'<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{escape(_preheader(report))}</div>'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{skin["bg"]};">'
        f'<tr><td align="center" style="padding:24px 10px;">'
        f'<table role="presentation" width="{WIDTH}" cellpadding="0" cellspacing="0" border="0" '
        f'style="width:100%;max-width:{WIDTH}px;background:{skin["surface"]};border:1px solid {skin["line"]};{border_radius}">'
        + "".join(body)
        + "</table></td></tr></table></body></html>"
    )


def _preheader(report: FinanceReport) -> str:
    if report.is_empty:
        return "No spending recorded."
    change = change_text(report)
    top = report.top_categories[0].name if report.top_categories else None
    bits = [f"{money(report, report.total_expense_minor)} across {report.transaction_count} transactions"]
    if change:
        bits.append(change)
    if top:
        bits.append(f"biggest: {top}")
    return " · ".join(bits)


def render_text(report: FinanceReport, test: bool = False) -> str:
    lines = [f"Kairos {report.title.lower()} · {report.period_label}", ""]
    if test:
        lines += ["(Test send)", ""]
    if report.summary:
        lines += [report.summary, ""]
    lines.append(f"Spent: {money(report, report.total_expense_minor)}")
    for text, _ in comparisons(report):
        lines.append(f"       {text}")
    lines.append(f"{report.previous_label.capitalize()}: {money(report, report.previous_expense_minor)}")
    if report.average_week_expense_minor is not None:
        lines.append(f"{report.average_weeks}-week average: {money(report, report.average_week_expense_minor)}")
    lines += [
        f"Income: {money(report, report.total_income_minor)}",
        f"Transactions: {report.transaction_count}",
        f"Per day: {money(report, report.average_daily_expense_minor)}",
    ]
    if report.top_categories:
        lines += ["", "Where it went:"]
        for line in report.top_categories:
            name = f"{line.emoji} {line.name}" if line.emoji else line.name
            lines.append(f"  {name}: {format_minor_units(line.expense_minor)} ({line.share_percent}%)")
    if report.budgets:
        lines += ["", "Budgets:"]
        for line in report.budgets:
            lines.append(
                f"  {line.category}: {format_minor_units(line.spent_minor)} of "
                f"{format_minor_units(line.limit_minor)} ({line.percent_used}%)"
            )
    if report.analysis:
        lines += ["", "Analysis:"] + [f"  - {point}" for point in report.analysis]
    if report.link:
        lines += ["", f"Open in Kairos: {report.link}"]
    settings_link = frontend_link("/finance#reports")
    lines += ["", f"Turn these emails off: {settings_link or 'the Finance page in Kairos'}"]
    return "\n".join(lines)


def render(report: FinanceReport, skin: Skin, test: bool = False) -> RenderedReport:
    """Draw the charts and both bodies. Charts are skipped for an empty period."""
    images: dict[str, bytes] = {}
    if not report.is_empty:
        images["daily"] = charts.daily_chart(report, skin)
        images["pie"] = charts.pie_chart(report, skin)
        if report.kind == "monthly":
            images["cumulative"] = charts.cumulative_chart(report, skin)

    # Placeholders; `build_message` swaps in real Content-IDs.
    html = render_html(report, skin, {name: f"cid:{{{name}}}" for name in images}, test=test)
    return RenderedReport(subject=subject_for(report, test), html=html, text=render_text(report, test), images=images)


def build_message(
    rendered: RenderedReport,
    sender: str,
    recipient: str,
    pdf: bytes | None,
    pdf_name: str,
) -> EmailMessage:
    """multipart/mixed[ alternative[ text, related[ html, images ] ], pdf ]."""
    domain = parseaddr(sender)[1].rpartition("@")[2] or "kairos.local"
    cids = {name: make_msgid(idstring=name, domain=domain) for name in rendered.images}

    html = rendered.html
    for name, cid in cids.items():
        html = html.replace(f"cid:{{{name}}}", f"cid:{cid[1:-1]}")

    message = EmailMessage()
    message["Subject"] = rendered.subject
    message["From"] = sender
    message["To"] = recipient
    settings_link = frontend_link("/finance#reports")
    if settings_link:
        message["List-Unsubscribe"] = f"<{settings_link}>"

    message.set_content(rendered.text)
    message.add_alternative(html, subtype="html")
    html_part = message.get_payload()[1]
    for name, png in rendered.images.items():
        html_part.add_related(png, maintype="image", subtype="png", cid=cids[name], filename=f"{name}.png")

    if pdf is not None:
        message.add_attachment(pdf, maintype="application", subtype="pdf", filename=pdf_name)

    return message


def display_sender(address: str) -> str:
    """`reports@x` -> `Kairos <reports@x>`, leaving a named address alone."""
    name, email = parseaddr(address)
    return formataddr((name or "Kairos", email))
