"""The card as a page for a phone: one HTML document without scripts or anything loaded from elsewhere."""

from html import escape

import qrcode

from app.card_text import TEXT, rupees

HEADERS = {
    "Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; "
                               "form-action 'none'; frame-ancestors 'self'",
}

CSS = """
:root{--ink:#16211f;--soft:#5a6663;--line:#e4e8e6;--mark:#00897b;--other:#a9b5b2}
*{box-sizing:border-box}
html{scrollbar-width:thin;scrollbar-color:#c3cbc8 transparent}
body{margin:0;background:#eef1f0;color:var(--ink);font:16px/1.5 system-ui,"Nirmala UI","Noto Sans Tamil","Noto Sans Telugu",sans-serif;-webkit-text-size-adjust:100%}
main{max-width:440px;margin:0 auto;padding:16px 16px 32px}
.card{background:#fff;border-radius:22px;padding:22px 20px;box-shadow:0 1px 2px rgba(20,40,36,.08),0 12px 32px -16px rgba(20,40,36,.25)}
.top{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:18px;font-size:14px;font-weight:600}
.brand{letter-spacing:.01em}
.tag{flex:none;padding:3px 11px;border-radius:99px;background:#eef1f0;font-size:13px}
.public .tag{background:#dff3ee}
h1{margin:0;font-size:25px;line-height:1.3;overflow-wrap:anywhere}
.dates{margin:4px 0 0;color:var(--soft)}
.sample,.warn{margin:14px 0 0;padding:8px 12px;border-radius:12px;background:#fff3d1;color:#5c4300;font-size:14px;font-weight:600}
.warn{background:#fde4df;color:#7a1f12}
.hero{margin:22px 0 0}
.hero span,.stats dt{color:var(--soft);font-size:14px}
.hero strong{display:block;font-size:42px;line-height:1.15;font-weight:700;overflow-wrap:anywhere}
.change{margin:6px 0 0;font-size:15px}
.stats{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:18px 0 0;padding:14px 0 0;border-top:1px solid var(--line)}
.stats div{display:flex;flex-direction:column;justify-content:space-between}
.stats dd{margin:0;font-size:19px;font-weight:600}
h2{margin:24px 0 10px;font-size:16px}
.rows{margin:22px 0 0;padding:0;list-style:none}
h2+.rows{margin-top:0}
.rows li{margin:0 0 14px}
.line{display:flex;justify-content:space-between;align-items:baseline;gap:12px}
.line b{font-weight:600;overflow-wrap:anywhere}
.line strong{flex:none;font-variant-numeric:tabular-nums}
.detail{display:block;color:var(--soft);font-size:13.5px}
.bar{display:block;height:10px;margin-top:5px;border-radius:0 4px 4px 0;background:var(--mark)}
.bar.other{background:var(--other)}
.columns{display:flex;align-items:flex-end;gap:2px;height:110px;border-bottom:1px solid var(--line)}
.columns i{flex:1;max-width:24px;min-width:0;height:100%;display:flex;align-items:flex-end}
.columns i::after{content:"";width:100%;height:var(--h);border-radius:4px 4px 0 0;background:var(--mark)}
.ends{display:flex;justify-content:space-between;gap:12px;margin:4px 0 0;color:var(--soft);font-size:13px}
details{margin-top:10px;font-size:14px}
summary{min-height:32px;cursor:pointer;color:#00695e;font-weight:600}
table{width:100%;border-collapse:collapse}
td{padding:5px 0;border-bottom:1px solid var(--line)}
td:last-child{text-align:right;font-variant-numeric:tabular-nums}
.empty{margin:26px 0 6px;font-size:18px;line-height:1.5}
.note{margin:12px 0 0;color:var(--soft);font-size:14px}
.qr{margin:16px 0 0;text-align:center}
.qr svg{display:block;width:184px;height:184px;margin:0 auto 8px}
.qr p{margin:4px 0 0}
/* To be typed on a phone: letters that look alike differ, and no underline hides a _ */
.qr a{display:block;margin-top:10px;color:var(--ink);font:16px/1.6 Consolas,"Roboto Mono",Menlo,monospace;text-decoration:none;overflow-wrap:anywhere;user-select:all}
.foot{margin:18px 6px 0;color:var(--soft);font-size:13px;text-align:center}
"""


def qr_svg(url):
    """The QR code as one SVG path. Every dark module is one unit wide."""
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    code.add_data(url)
    code.make(fit=True)
    matrix = code.get_matrix()
    path = []
    for y, row in enumerate(matrix):
        x = 0
        while x < len(row):
            start = x
            while x < len(row) and row[x]:
                x += 1
            if x > start:
                path.append(f"M{start} {y}h{x - start}v1h-{x - start}z")
            x += 1
    size = len(matrix)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges" role="img" '
            f'aria-label="QR"><path fill="#fff" d="M0 0h{size}v{size}H0z"/><path class="qr-dark" fill="#000" d="{"".join(path)}"/></svg>')


def _bars(bars):
    most = max((row["value"] for row in bars["rows"] if row.get("bar", True)), default=0) or 1
    rows = []
    for row in bars["rows"]:
        # The whole of last month is not on the scale of a few days, so it is a number without a bar.
        width = max(1.5, row["value"] / most * 100) if row["value"] > 0 and row.get("bar", True) else 0
        detail = f'<span class="detail">{escape(row["detail"])}</span>' if row.get("detail") else ""
        rows.append(f'<li><div class="line"><b>{escape(row["label"])}</b><strong>{escape(row["shown"])}</strong></div>{detail}'
                    f'<span class="bar{"" if row.get("main", True) else " other"}" style="width:{width:.1f}%"></span></li>')
    heading = f'<h2>{escape(bars["title"])}</h2>' if bars["title"] else ""
    return f'{heading}<ul class="rows">{"".join(rows)}</ul>'


def _columns(columns, text):
    rows = columns["rows"]
    most = max(row["value"] for row in rows) or 1
    marks = "".join(f'<i title="{escape(row["label"])}: {escape(row["shown"])}" style="--h:{row["value"] / most * 100:.1f}%"></i>' for row in rows)
    table = "".join(f'<tr><td>{escape(row["label"])}</td><td>{escape(row["shown"])}</td></tr>' for row in rows)
    return (f'<h2>{escape(columns["title"])}</h2><div class="columns" aria-hidden="true">{marks}</div>'
            f'<p class="ends"><span>{escape(rows[0]["label"])}</span><span>{escape(rows[-1]["label"])}</span></p>'
            f'<details><summary>{escape(text["date"])} · {escape(text["amount"])}</summary><table>{table}</table></details>')


def _business(business, text):
    parts = []
    if business["items"]:
        rows = "".join(
            f'<li><div class="line"><b>{escape(item["item"])}</b><strong>'
            f'{escape(rupees(item["price"])) if item["price"] is not None else escape(text["ask_price"])}</strong></div></li>'
            for item in business["items"])
        parts.append(f'<h2>{escape(text["sell"])}</h2><ul class="rows">{rows}</ul>')
    if business["area"]:
        parts.append(f'<h2>{escape(text["area"])}</h2><p class="dates">{escape(business["area"])}</p>')
    if not business["name"] and not business["items"]:
        parts.append(f'<p class="empty">{escape(text["nothing_yet"])}</p>')
    return "".join(parts)


def _document(language, heading, body, public=False):
    return ('<!doctype html><html lang="' + language + '"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow">'
            f'<title>{escape(heading)} · Saakh</title><style>{CSS}</style></head>'
            f'<body{" class=public" if public else ""}><main>{body}</main></body></html>')


def render(view, url, local_only):
    text = TEXT[view["language"]]
    business = view.get("business")
    heading = (business or {}).get("name") or view["title"]
    parts = [f'<div class="top"><span class="brand">Saakh</span><span class="tag">{escape(text["public" if view["public"] else "private"])}</span></div>',
             f"<h1>{escape(heading)}</h1>"]
    if view.get("dates"):
        parts.append(f'<p class="dates">{escape(view["dates"])}</p>')
    if view["sample"]:
        parts.append(f'<p class="sample">{escape(text["sample"])}</p>')
    if view.get("draft"):
        parts.append(f'<p class="note">{escape(text["draft_note"])}</p>')
    if business:
        parts.append(_business(business, text))
    if view.get("empty"):
        parts.append(f'<p class="empty">{escape(view["empty"])}</p>')
    if view.get("hero"):
        parts.append(f'<p class="hero"><span>{escape(view["hero"]["label"])}</span><strong>{escape(view["hero"]["shown"])}</strong></p>')
    if view.get("change"):
        parts.append(f'<p class="change">{escape(view["change"])}</p>')
    if view.get("stats"):
        parts.append('<dl class="stats">' + "".join(f"<div><dt>{escape(a)}</dt><dd>{escape(b)}</dd></div>" for a, b in view["stats"]) + "</dl>")
    if view.get("columns"):
        parts.append(_columns(view["columns"], text))
    if view.get("bars"):
        parts.append(_bars(view["bars"]))
    parts += [f'<p class="note">{escape(note)}</p>' for note in view.get("notes") or ()]
    page = f'<article class="card">{"".join(parts)}</article>'
    if not view.get("draft"):  # A draft is for the owner's eyes, so there is nothing to scan yet.
        page += (f'<section class="card qr">{qr_svg(url)}'
                 + (f'<p class="warn">{escape(text["local_only"])}</p>' if local_only else f'<p>{escape(text["scan"])}</p>')
                 + f'<p><a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(url)}</a></p></section>')
    elif local_only:
        page += f'<p class="warn">{escape(text["local_only"])}</p>'
    if not view["public"]:
        page += f'<p class="foot">{escape(text["private_note"].format(date=view["expires"]))}</p>'
    return _document(view["language"], heading, page + f'<p class="foot">{escape(text["ai"])}</p>', view["public"])


def message(language, text):
    return _document(language, "Saakh", f'<article class="card"><div class="top"><span class="brand">Saakh</span></div><p class="empty">{text}</p></article>')


NOT_FOUND = ('This card is not available.<br><span lang="te">ఈ కార్డ్ అందుబాటులో లేదు.</span><br>'
             '<span lang="ta">இந்தக் கார்டு கிடைக்கவில்லை.</span>')
BUSY = ('Too many requests. Please try again in a minute.<br><span lang="te">ఒక నిమిషం తర్వాత మళ్ళీ ప్రయత్నించండి.</span><br>'
        '<span lang="ta">ஒரு நிமிடம் கழித்து மீண்டும் முயற்சிக்கவும்.</span>')
