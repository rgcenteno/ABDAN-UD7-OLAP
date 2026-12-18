# Utilidades para diagramas con estilo AWS (iconos simplificados)
FONT = "Inter, 'Amazon Ember', 'Helvetica Neue', Arial, sans-serif"
CAT = {  # degradados de las categorías de iconos de AWS
    "analytics": ("#4D27A8", "#A166FF"),
    "storage": ("#1B660F", "#6CAE3E"),
    "security": ("#BD0816", "#F54749"),
    "mgmt": ("#B0084D", "#FF4F8B"),
    "database": ("#2E27AD", "#527FFF"),
    "integration": ("#B0084D", "#FF4F8B"),
    "user": ("#232F3E", "#545B64"),
}
class D:
    def __init__(s, w, h, title, subtitle=""):
        s.w, s.h, s.el = w, h, []
        s.defs = [f'<filter id="sh" x="-5%" y="-5%" width="110%" height="120%"><feDropShadow dx="0" dy="1.5" stdDeviation="2" flood-color="#000" flood-opacity="0.12"/></filter>']
        for k, (a, b) in CAT.items():
            s.defs.append(f'<linearGradient id="g{k}" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient>')
        s.markers = set()
        s.el.append(f'<rect width="{w}" height="{h}" fill="#FFFFFF"/>')
        s.text(40, 50, title, 26, 700, "#232F3E")
        if subtitle: s.text(40, 80, subtitle, 15, 400, "#545B64")
    def text(s, x, y, t, size=13, weight=400, color="#232F3E", anchor="start", italic=False):
        t = t.replace("&", "&amp;").replace("<", "&lt;")
        st = ' font-style="italic"' if italic else ""
        s.el.append(f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}"{st}>{t}</text>')
    def lines(s, x, y, ts, size=12.5, color="#232F3E", anchor="middle", lh=16, weight=400):
        for i, t in enumerate(ts): s.text(x, y + i * lh, t, size, weight, color, anchor)
    def group(s, x, y, w, h, label, color, dash=False, fill="none", icon=None):
        da = ' stroke-dasharray="6 5"' if dash else ""
        s.el.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="{fill}" stroke="{color}" stroke-width="1.6"{da}/>')
        if icon:
            s.el.append(f'<rect x="{x}" y="{y}" width="28" height="28" fill="{color}"/>')
            s.text(x + 14, y + 19, icon, 11, 700, "#FFFFFF", "middle")
            s.text(x + 38, y + 19, label, 14, 600, color)
        else:
            s.text(x + 12, y + 20, label, 13.5, 600, color)
    def svc(s, cx, cy, cat, abbr, label_lines, size=56):
        x, y = cx - size / 2, cy - size / 2
        s.el.append(f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="6" fill="url(#g{cat})" filter="url(#sh)"/>')
        s.text(cx, cy + 5, abbr, 13 if len(abbr) > 3 else 16, 700, "#FFFFFF", "middle")
        s.lines(cx, cy + size / 2 + 18, label_lines, 12.5, "#232F3E", "middle", 15, 600)
    def note(s, x, y, w, h, ts, color="#545B64", fill="#F2F3F3"):
        s.el.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{fill}" stroke="#D5DBDB"/>')
        s.lines(x + 12, y + 20, ts, 12, color, "start", 16)
    def badge(s, cx, cy, n, color="#232F3E"):
        s.el.append(f'<circle cx="{cx}" cy="{cy}" r="11" fill="{color}"/>')
        s.text(cx, cy + 4.5, str(n), 12, 700, "#FFFFFF", "middle")
    def arrow(s, pts, color="#545B64", dash=False, label=None, lpos=None, both=False, lcolor=None):
        mid = f"m{color[1:]}"
        if mid not in s.markers:
            s.markers.add(mid)
            s.defs.append(f'<marker id="{mid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{color}"/></marker>')
        d = "M" + " L".join(f"{x},{y}" for x, y in pts)
        da = ' stroke-dasharray="5 4"' if dash else ""
        ms = f' marker-start="url(#{mid})"' if both else ""
        s.el.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.8"{da} marker-end="url(#{mid})"{ms}/>')
        if label:
            lx, ly = lpos
            w = 7.0 * max(len(t) for t in (label if isinstance(label, list) else [label])) + 10
            ls = label if isinstance(label, list) else [label]
            s.el.append(f'<rect x="{lx - w/2}" y="{ly - 13}" width="{w}" height="{16 * len(ls) + 4}" rx="3" fill="#FFFFFF" opacity="0.92"/>')
            s.lines(lx, ly, ls, 11.5, lcolor or color, "middle", 16, 600)
    def save(s, path):
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{s.w}" height="{s.h}" viewBox="0 0 {s.w} {s.h}"><defs>{"".join(s.defs)}</defs>{"".join(s.el)}</svg>'
        open(path, "w").write(svg)
