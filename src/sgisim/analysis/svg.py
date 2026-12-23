"""Small inline-SVG charts: no JavaScript, no external files, light and dark mode."""
from __future__ import annotations

from html import escape

# Reference categorical palette (fixed order, validated light/dark steps).
LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
DARK = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]

# Outcomes keep one color with a meaning; categories from custom rules get the reference palette.
OUTCOMES = {"doom": "#c8323b", "golden_cage": "#e39a12", "intermediate": "#737b83", "utopia": "#257de0"}

STYLE = "<style>" + "".join(f".f{i}{{fill:{c}}}.s{i}{{stroke:{c}}}" for i, c in enumerate(LIGHT)) + \
    ".ink{fill:#191919}.ink2{fill:#666666}.grid{stroke:#e7e7e7}.axis{stroke:#c2c2c2}.gap{stroke:#ffffff}.hollow{fill:none}" + \
    "".join(f".o-{k}{{fill:{c}}}" for k, c in OUTCOMES.items()) + \
    "@media (prefers-color-scheme: dark){" + \
    "".join(f".f{i}{{fill:{c}}}.s{i}{{stroke:{c}}}" for i, c in enumerate(DARK)) + \
    ".ink{fill:#efefef}.ink2{fill:#9c9c9c}.grid{stroke:#303030}.axis{stroke:#474747}.gap{stroke:#191919}}" + \
    "text{font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:12px}</style>"


def _slot(i: int) -> int:
    return i % len(LIGHT)


def _fill(i: int, category: str) -> str:
    return f"o-{category}" if category in OUTCOMES else f"f{_slot(i)}"


def _legend(names: list[str], y: int) -> str:
    out, x = [], 0
    for i, name in enumerate(names):
        mark = f'<rect x="{x}" y="{y - 9}" width="10" height="10" rx="2" class="{_fill(i, name)}"/>'
        out.append(mark + f'<text x="{x + 18}" y="{y}" class="ink2">{escape(name)}</text>')
        x += 30 + 7 * len(name)
    return "".join(out)


def stacked_bars(rows: list[tuple[str, dict[str, int]]], categories: list[str], width: int = 720) -> str:
    """One 100% bar per row, label on its own line above; segments in the fixed category order."""
    label_h, bar_h, gap, top = 16, 22, 14, 30
    height = top + len(rows) * (label_h + bar_h + gap) + 10
    plot_w = width - 10
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
             f'height="{height}" role="img" aria-label="Outcome distribution">{STYLE}', _legend(categories, 14)]
    for r, (label, counts) in enumerate(rows):
        y0 = top + r * (label_h + bar_h + gap)
        y = y0 + label_h
        total = sum(counts.values()) or 1
        parts.append(f'<text x="0" y="{y0 + 11}" class="ink">{escape(label)}</text>')
        x = 0.0
        for c_i, cat in enumerate(categories):
            n = counts.get(cat, 0)
            if not n:
                continue
            w = plot_w * n / total
            pct = round(100 * n / total)
            parts.append(f'<rect x="{x:.1f}" y="{y}" width="{max(w - 2, 1):.1f}" height="{bar_h}" rx="4" '
                         f'class="{_fill(c_i, cat)}"><title>{escape(label)}: {escape(cat)} {n} ({pct}%)</title></rect>')
            if w > 40:
                ink = "#0b0b0b" if cat == "golden_cage" or cat not in OUTCOMES and _slot(c_i) == 3 else "#ffffff"
                parts.append(f'<text x="{x + 6:.1f}" y="{y + bar_h / 2 + 4}" fill="{ink}">{pct}%</text>')
            x += w
    parts.append("</svg>")
    return "".join(parts)


def line_chart(series: list[tuple[str, list[tuple[int, float]]]], y_max: float = 100, title: str = "",
               width: int = 340, height: int = 200) -> str:
    left, right, top, bottom = 34, 10, 34, 26
    xs = [x for _, pts in series for x, _ in pts] or [0, 1]
    x_min, x_max = min(xs), max(xs) if max(xs) > min(xs) else min(xs) + 1
    pw, ph = width - left - right, height - top - bottom

    def px(x):
        return left + pw * (x - x_min) / (x_max - x_min)

    def py(y):
        return top + ph * (1 - y / y_max)

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
             f'height="{height}" role="img" aria-label="{escape(title)}">{STYLE}',
             f'<text x="0" y="14" class="ink" font-weight="600">{escape(title)}</text>']
    for tick in (0, y_max / 2, y_max):
        y = py(tick)
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" class="grid" stroke-width="1"/>'
                     f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end" class="ink2">{tick:g}</text>')
    parts.append(f'<line x1="{left}" y1="{py(0):.1f}" x2="{width - right}" y2="{py(0):.1f}" class="axis"/>')
    for x, anchor in ((x_min, "start"), (x_max, "end")):
        parts.append(f'<text x="{px(x):.1f}" y="{height - 8}" text-anchor="{anchor}" class="ink2">T{x}</text>')
    for i, (label, pts) in enumerate(series):
        if not pts:
            continue
        d = " ".join(f"{'M' if k == 0 else 'L'}{px(x):.1f},{py(y):.1f}" for k, (x, y) in enumerate(pts))
        parts.append(f'<path d="{d}" fill="none" stroke-width="2" stroke-linejoin="round" class="s{_slot(i)}"/>')
        for x, y in pts:
            parts.append(f'<circle cx="{px(x):.1f}" cy="{py(y):.1f}" r="6" fill="transparent">'
                         f'<title>{escape(label)}, T{x}: {y:.1f}</title></circle>')
    parts.append("</svg>")
    return "".join(parts)


def legend(names: list[str], swatch: str = "line", width: int = 720) -> str:
    """Vertical legend: one row per series, so long combination labels are never cut."""
    height = 18 * len(names)
    rows = []
    for i, name in enumerate(names):
        y = 18 * i + 13
        mark = (f'<line x1="0" y1="{y - 4}" x2="14" y2="{y - 4}" stroke-width="2" class="s{_slot(i)}"/>' if swatch == "line"
                else f'<rect x="0" y="{y - 9}" width="10" height="10" rx="2" class="f{_slot(i)}"/>')
        rows.append(mark + f'<text x="20" y="{y}" class="ink2">{escape(name)}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
            f'height="{height}">{STYLE}{"".join(rows)}</svg>')


def differences(rows: list[tuple[str, float, float | None, float | None, bool]], a: str, b: str, width: int = 720) -> str:
    """One line per measure: the difference A - B as a dot, its interval as a bar, zero in the middle. Filled = clear."""
    left, right, top, step = 150, 20, 44, 26
    height = top + step * len(rows) + 24
    reach = max([1.0, *(abs(x) for _, d, lo, hi, _ in rows for x in (d, lo, hi) if x is not None)])
    px = lambda v: left + (width - left - right) * (v + reach) / (2 * reach)
    zero, bottom = px(0), top + step * len(rows)
    short = lambda s: s if len(s) <= 34 else s[:33] + "…"
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
             f'role="img" aria-label="Differences with 95% intervals">{STYLE}',
             f'<text x="{zero - 10:.1f}" y="16" text-anchor="end" class="ink2">higher for {escape(short(b))}</text>',
             f'<text x="{zero + 10:.1f}" y="16" class="ink2">higher for {escape(short(a))}</text>',
             f'<line x1="{zero:.1f}" y1="24" x2="{zero:.1f}" y2="{bottom}" class="axis"/>']
    for x in (-reach, reach):
        parts.append(f'<text x="{px(x):.1f}" y="{bottom + 16}" text-anchor="{"start" if x < 0 else "end"}" class="ink2">{x:+.0f}</text>')
    parts.append(f'<text x="{zero:.1f}" y="{bottom + 16}" text-anchor="middle" class="ink2">0</text>')
    for i, (label, d, lo, hi, clear) in enumerate(rows):
        y = top + step * i + 6
        parts.append(f'<text x="0" y="{y + 4}" class="ink">{escape(label)}</text>')
        if lo is not None and hi is not None:
            parts.append(f'<line x1="{px(lo):.1f}" y1="{y}" x2="{px(hi):.1f}" y2="{y}" stroke-width="{3 if clear else 1.5}" class="s0"/>')
        parts.append(f'<circle cx="{px(d):.1f}" cy="{y}" r="5" stroke-width="2" class="s0 {"f0" if clear else "hollow"}">'
                     f'<title>{escape(label)}: {d:+.1f}</title></circle>')
    return "".join(parts) + "</svg>"
