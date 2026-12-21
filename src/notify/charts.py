"""
Report charts, drawn as PNGs in the reader's skin.

Email apps run no scripts and load no remote images, so the charts travel
inside the message as attachments the HTML points at (`cid:`), and the PDF
embeds the same images. matplotlib draws them with the Kairos fonts, so a
chart reads like the Finance page it summarises.

Charts carry no emoji: the TrueType faces have none, and a missing-glyph box
looks worse than a plain name.
"""

from __future__ import annotations

import io
import re
from datetime import date

import matplotlib

matplotlib.use("Agg")  # no display: this runs in a scheduled task

from matplotlib import font_manager  # noqa: E402
from matplotlib import pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter, MaxNLocator  # noqa: E402

from src.finance.money import from_minor_units  # noqa: E402
from src.finance.reports import FinanceReport  # noqa: E402
from src.notify.skins import Skin  # noqa: E402

DPI = 200  # sharp on phone screens; the HTML shows them at half size

_EMOJI = re.compile(
    "[\U0001f000-\U0001faff\u2600-\u27bf\ufe0f\u200d\U0001f1e6-\U0001f1ff]+"
)


def strip_emoji(text: str) -> str:
    return _EMOJI.sub("", text).strip()


def _font(skin: Skin, filename: str, size: float) -> font_manager.FontProperties:
    return font_manager.FontProperties(fname=str(skin.font_path(filename)), size=size)


def _compact(value: float) -> str:
    """Axis labels: 1,200 -> 1.2k, so a busy month's axis stays narrow."""
    if abs(value) >= 1000:
        return f"{value / 1000:.1f}k".replace(".0k", "k")
    return f"{value:.0f}"


def _figure(skin: Skin, width_in: float, height_in: float):
    figure, axes = plt.subplots(figsize=(width_in, height_in), dpi=DPI)
    figure.patch.set_facecolor(skin["surface"])
    axes.set_facecolor(skin["surface"])
    for side in ("top", "right", "left"):
        axes.spines[side].set_visible(False)
    axes.spines["bottom"].set_color(skin["line-strong"])
    axes.tick_params(colors=skin["muted"], length=0, pad=6)
    axes.grid(axis="y", color=skin["line"], linewidth=0.6)
    axes.set_axisbelow(True)
    return figure, axes


def _style_ticks(axes, skin: Skin) -> None:
    tick_font = _font(skin, skin.fonts.data, 7)
    for label in axes.get_xticklabels() + axes.get_yticklabels():
        label.set_fontproperties(tick_font)
        label.set_color(skin["muted"])


def _png(figure) -> bytes:
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", facecolor=figure.get_facecolor(), bbox_inches="tight", pad_inches=0.12)
    plt.close(figure)
    return buffer.getvalue()


def daily_chart(report: FinanceReport, skin: Skin) -> bytes:
    """Spend per day, with the period's daily average as a dashed rule."""
    days = [day for day, _ in report.daily]
    values = [float(from_minor_units(minor)) for _, minor in report.daily]
    average = float(from_minor_units(report.average_daily_expense_minor))

    figure, axes = _figure(skin, 5.6, 2.1)
    positions = range(len(days))

    colors = [
        skin["accent"] if value > average and average > 0 else skin["accent"] + "99"
        for value in values
    ]
    axes.bar(positions, values, width=0.68 if report.kind == "weekly" else 0.72, color=colors, linewidth=0)
    if average > 0:
        axes.axhline(average, color=skin["text"], linewidth=0.8, linestyle=(0, (3, 3)), alpha=0.55)
        axes.text(
            -0.5,
            average,
            f"avg {_compact(average)} ",
            ha="right",
            va="center",
            color=skin["muted"],
            fontproperties=_font(skin, skin.fonts.data, 6.5),
        )

    if report.kind == "weekly":
        labels = [f"{day:%a}" for day in days]
        if skin.is_edgerunner:
            labels = [label.upper() for label in labels]
        axes.set_xticks(list(positions), labels)
    else:
        ticks = [i for i, day in enumerate(days) if day.day == 1 or day.day % 5 == 0]
        axes.set_xticks(ticks, [str(days[i].day) for i in ticks])

    axes.set_xlim(-0.6, len(days) - 0.4)
    axes.yaxis.set_major_locator(MaxNLocator(nbins=4, min_n_ticks=2))
    axes.yaxis.set_major_formatter(FuncFormatter(lambda value, _: _compact(value)))
    axes.set_ylim(bottom=0, top=max(values + [average, 1.0]) * 1.12)
    _style_ticks(axes, skin)
    return _png(figure)


def cumulative_chart(report: FinanceReport, skin: Skin) -> bytes:
    """Running total this period against the previous one, day by day."""
    figure, axes = _figure(skin, 5.6, 2.1)

    def running(series: tuple[tuple[date, int], ...]) -> list[float]:
        total, out = 0, []
        for _, minor in series:
            total += minor
            out.append(float(from_minor_units(total)))
        return out

    current = running(report.daily)
    previous = running(report.previous_daily)

    axes.plot(range(1, len(previous) + 1), previous, color=skin["muted"], linewidth=1.2, linestyle=(0, (4, 3)))
    axes.plot(range(1, len(current) + 1), current, color=skin["accent"], linewidth=2.0)
    axes.fill_between(range(1, len(current) + 1), current, color=skin["accent"], alpha=0.12, linewidth=0)

    label_font = _font(skin, skin.fonts.data, 6.5)
    if previous:
        axes.text(len(previous), previous[-1], f" {skin.label('last month') if report.kind == 'monthly' else skin.label('last week')}",
                  color=skin["muted"], fontproperties=label_font, va="center")
    if current:
        axes.text(len(current), current[-1], f" {skin.label('this month') if report.kind == 'monthly' else skin.label('this week')}",
                  color=skin["accent"], fontproperties=label_font, va="center")

    longest = max(len(current), len(previous), 1)
    axes.set_xlim(1, longest + max(4, longest * 0.22))
    axes.yaxis.set_major_locator(MaxNLocator(nbins=4, min_n_ticks=2))
    axes.yaxis.set_major_formatter(FuncFormatter(lambda value, _: _compact(value)))
    axes.set_xticks([tick for tick in (1, 8, 15, 22, 29) if tick <= longest] if report.kind == "monthly" else list(range(1, longest + 1)))
    axes.set_ylim(bottom=0)
    _style_ticks(axes, skin)
    return _png(figure)


def category_chart(report: FinanceReport, skin: Skin, limit: int = 12) -> bytes:
    """Horizontal bars for the biggest categories, largest at the top."""
    lines = list(report.all_categories[:limit])
    height = 0.32 * max(len(lines), 1) + 0.4
    figure, axes = _figure(skin, 5.6, height)
    axes.grid(axis="y", visible=False)
    axes.grid(axis="x", color=skin["line"], linewidth=0.6)
    axes.spines["bottom"].set_visible(False)

    names = [strip_emoji(line.name) for line in lines][::-1]
    values = [float(from_minor_units(line.expense_minor)) for line in lines][::-1]
    colors = [skin["accent"] if i == len(values) - 1 else skin["accent"] + "aa" for i in range(len(values))]

    axes.barh(range(len(values)), values, color=colors, height=0.62, linewidth=0)
    axes.set_yticks(range(len(values)), names)
    axes.xaxis.set_major_locator(MaxNLocator(nbins=4))
    axes.xaxis.set_major_formatter(FuncFormatter(lambda value, _: _compact(value)))
    _style_ticks(axes, skin)
    for label in axes.get_yticklabels():
        label.set_fontproperties(_font(skin, skin.fonts.body, 7.5))
        label.set_color(skin["text"])
    return _png(figure)


PIE_SLICES = 6


def _slice_colors(skin: Skin, count: int) -> list[str]:
    """Distinct colours from the skin, accent first, then the rest of its palette."""
    palette: list[str] = []
    for token in ("accent", "pace-good", "pace-warn", "pace-fast", "pace-over", "muted", "line-strong", "faint"):
        color = skin[token].lower()
        if color not in palette:
            palette.append(color)
    while len(palette) < count:
        palette += palette
    return palette[:count]


def pie_chart(report: FinanceReport, skin: Skin) -> bytes:
    """
    Share of spending by category, as a donut with a legend beside it. The
    largest categories get their own slice; the rest are pooled as "Other".
    """
    lines = list(report.all_categories)
    slices = [(strip_emoji(line.name), line.expense_minor, line.share_percent) for line in lines[:PIE_SLICES - 1]]
    rest = lines[PIE_SLICES - 1 :]
    if len(rest) == 1:
        slices.append((strip_emoji(rest[0].name), rest[0].expense_minor, rest[0].share_percent))
    elif rest:
        other_minor = sum(line.expense_minor for line in rest)
        other_share = sum((line.share_percent for line in rest), start=type(rest[0].share_percent)(0))
        # Not "Other": a ledger may have a category of that name already.
        slices.append((f"{len(rest)} more", other_minor, other_share))

    figure, axes = plt.subplots(figsize=(5.6, 2.4), dpi=DPI)
    figure.patch.set_facecolor(skin["surface"])
    axes.set_facecolor(skin["surface"])

    colors = _slice_colors(skin, len(slices))
    values = [float(from_minor_units(minor)) for _, minor, _ in slices]
    axes.pie(
        values,
        colors=colors,
        startangle=90,
        counterclock=False,
        wedgeprops={"width": 0.38, "edgecolor": skin["surface"], "linewidth": 1.5},
        center=(0, 0),
        radius=1.0,
    )
    axes.set_aspect("equal")
    axes.set_xlim(-1.15, 3.9)
    axes.set_ylim(-1.15, 1.15)
    axes.axis("off")

    total_font = _font(skin, skin.fonts.display, 9)
    axes.text(0, 0.08, _compact(float(from_minor_units(report.total_expense_minor))), ha="center", va="center",
              color=skin["text"], fontproperties=total_font)
    axes.text(0, -0.22, report.currency, ha="center", va="center", color=skin["muted"],
              fontproperties=_font(skin, skin.fonts.data, 6))

    name_font = _font(skin, skin.fonts.body, 7.5)
    data_font = _font(skin, skin.fonts.data, 7)
    step = 2.0 / max(len(slices), 1)
    top = 1.0 - step / 2
    for index, ((name, _, share), color) in enumerate(zip(slices, colors)):
        y = top - index * step
        axes.add_patch(plt.Rectangle((1.45, y - 0.07), 0.14, 0.14, color=color, transform=axes.transData, clip_on=False))
        axes.text(1.7, y, name[:22], va="center", color=skin["text"], fontproperties=name_font)
        axes.text(3.85, y, f"{share}%", va="center", ha="right", color=skin["muted"], fontproperties=data_font)

    return _png(figure)
