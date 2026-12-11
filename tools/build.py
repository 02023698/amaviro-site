#!/usr/bin/env python3
"""Builds amaviro.app from the design pages (design/*.dc.html) into docs/, which GitHub Pages serves.

    python3 tools/build.py

- Each page's text and lists come from its own data code, run in Apple's JavaScriptCore (tools/page-data.swift).
- Templates (sc-for, sc-if, {{…}}) become plain HTML; no framework, nothing to download but the fonts.
- The Home page is the 3D night city (design/Home.city.html); three.js is served from /assets/three/.
- site.json holds what changes: publisher, support email, TestFlight and App Store links, the latest beta.
"""
import html, json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = json.load(open(os.path.join(ROOT, "site.json"), encoding="utf-8"))
OUT = os.path.join(ROOT, "docs")
DOMAIN = CFG["domain"]

PAGES = [  # design file, output path, address
    ("Main.dc.html", "index.html", "/"),
    ("Features.dc.html", "features/index.html", "/features/"),
    ("Plus.dc.html", "plus/index.html", "/plus/"),
    ("Support.dc.html", "support/index.html", "/support/"),
    ("Legal.dc.html", "privacy/index.html", "/privacy/"),
]
LINKS = {"Main.dc.html": "/", "Features.dc.html": "/features/", "Plus.dc.html": "/plus/",
         "Support.dc.html": "/support/", "Legal.dc.html": "/privacy/"}

# MARK: Data and templates

def page_data(design_path):
    r = subprocess.run(["swift", os.path.join(ROOT, "tools/page-data.swift"), design_path], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"Reading {design_path} failed:\n{r.stderr}")
    return json.loads(r.stdout or "{}")

def lookup(expr, ctx):
    expr = expr.strip()
    if expr in ("true", "false"):
        return expr == "true"
    v = ctx
    for part in expr.split("."):
        v = v.get(part) if isinstance(v, dict) else None
    return v

def subst(text, ctx):
    def one(m):
        v = lookup(m.group(1), ctx)
        if v is None: return ""
        if isinstance(v, bool): return "true" if v else "false"
        return html.escape(str(v), quote=True)
    return re.sub(r"\{\{\s*([^}]+?)\s*\}\}", one, text)

OPEN = re.compile(r"<sc-(for|if)\b([^>]*)>")

def attr(attrs, name):
    m = re.search(name + r'="\{\{\s*([^}]+?)\s*\}\}"', attrs) or re.search(name + r'="([^"]*)"', attrs)
    return m.group(1) if m else None

def close_of(t, start, kind):
    """The end of the body and of the closing tag for a <sc-kind> opened before `start` (nested ones counted)."""
    depth, pos = 1, start
    pat = re.compile(r"<sc-%s\b[^>]*>|</sc-%s>" % (kind, kind))
    while True:
        m = pat.search(t, pos)
        if not m: sys.exit(f"Unclosed <sc-{kind}>")
        depth += -1 if m.group(0).startswith("</") else 1
        if depth == 0: return m.start(), m.end()
        pos = m.end()

def render(t, ctx, tour_current):
    out, pos = [], 0
    while True:
        m = OPEN.search(t, pos)
        if not m:
            out.append(subst(t[pos:], ctx)); break
        out.append(subst(t[pos:m.start()], ctx))
        kind, attrs = m.group(1), m.group(2)
        body_end, close_end = close_of(t, m.end(), kind)
        body = t[m.end():body_end]
        if kind == "for":
            var = attr(attrs, "as")
            for item in (lookup(attr(attrs, "list"), ctx) or []):
                out.append(render(body, {**ctx, var: item}, tour_current))
        else:
            cond = attr(attrs, "value")
            if cond.startswith("show."):
                # A tour panel: every one is on the page; the tour script shows one at a time.
                name = cond.split(".", 1)[1]
                hidden = "" if name == tour_current else " hidden"
                out.append(f'<div class="tour-panel" data-panel="{name}"{hidden}>' + render(body, ctx, tour_current) + "</div>")
            elif cond == "t.showProgress":
                out.append(render(body, ctx, tour_current))  # shown on the current tab by CSS
            elif lookup(cond, ctx):
                out.append(render(body, ctx, tour_current))
        pos = close_end
    return "".join(out)

# MARK: Page scripts

TOUR_CSS = (".tour-panel{display:contents}.tour-panel[hidden]{display:none}"
            ".tour-tab:not(.on) .tour-progress,.tour.manual .tour-progress{display:none}")
TOUR_JS = """<script>
// The feature tour: moves on every 7 seconds until a feature is picked. Panels restart their animation when shown.
(() => {
  const root = document.querySelector('.tour'); if (!root) return;
  const tabs = [...root.querySelectorAll('.tour-tab')], panels = [...root.querySelectorAll('.tour-panel')];
  // The line and device under the picture follow the feature shown (they stayed on the first one's).
  const caption = root.querySelector('.tour-caption'), device = caption && caption.nextElementSibling;
  let i = Math.max(0, tabs.findIndex(t => t.classList.contains('on'))), manual = false;
  function show(k) {
    i = k;
    tabs.forEach((t, n) => { t.classList.toggle('on', n === k); t.setAttribute('aria-selected', String(n === k)); });
    panels.forEach(p => { p.hidden = p.dataset.panel !== tabs[k].dataset.tab; });
    const td = tabs[k].querySelector('.td');
    if (caption && td) caption.textContent = td.textContent;
    if (device && tabs[k].dataset.device) device.textContent = tabs[k].dataset.device;
    const bar = tabs[k].querySelector('.tour-progress');
    if (bar) { bar.style.animation = 'none'; void bar.offsetWidth; bar.style.animation = ''; }
  }
  tabs.forEach((t, n) => t.addEventListener('click', () => { manual = true; root.classList.add('manual'); show(n); }));
  setInterval(() => { if (!manual && !document.hidden) show((i + 1) % tabs.length); }, 7000);
})();
</script>"""

def method_source(script, name):
    """A method's text from the design's component class (braces counted)."""
    i = script.find(name + "() {")
    if i < 0: return None
    depth, j = 0, script.index("{", i)
    while True:
        c = script[j]
        depth += (c == "{") - (c == "}")
        j += 1
        if depth == 0: return script[i:j]

# MARK: Placeholders and links

def fix_links(page):
    def one(m):
        url = m.group(1)
        for design, path in LINKS.items():
            if url.startswith(design):
                rest = url[len(design):]
                if design == "Legal.dc.html" and rest == "#terms": return 'href="/privacy/#terms"'
                return f'href="{path}{rest}"'
        if url.startswith("assets/"): return f'href="/{url}"'
        return m.group(0)
    page = re.sub(r'href="([^"]*)"', one, page)
    return re.sub(r'src="assets/', 'src="/assets/', page)

def must(page, old, new, file):
    if old not in page: sys.exit(f"{file}: expected text not found:\n{old[:120]}")
    return page.replace(old, new)

def contact_link():
    return f'<a href="mailto:{CFG["supportEmail"]}">{CFG["supportEmail"]}</a>' if CFG["supportEmail"] else None

def fill(page, design):
    page = page.replace("[PUBLISHER NAME]", html.escape(CFG["publisher"]))
    page = page.replace("[2 working days]", html.escape(CFG["responseTime"]))
    email = CFG["supportEmail"]
    if design == "Main.dc.html":
        if CFG["appStoreURL"]:
            page = page.replace('<a class="btn btn-primary" href="#">', f'<a class="btn btn-primary" href="{CFG["appStoreURL"]}">', 1)
        else:
            # Before launch: the beta is the way in.
            page = re.sub(r'<a class="btn btn-primary" href="#">.*?</a>\s*<a class="btn btn-outline" href="Support\.dc\.html#beta">Join the TestFlight Beta</a>',
                          '<a class="btn btn-primary" href="Support.dc.html#beta">Join the Beta</a>\n'
                          '        <span class="btn btn-outline" style="cursor:default;color:#979D97">Coming Soon to the App Store</span>',
                          page, count=1, flags=re.S)
        page = page.replace('<a href="mailto:[SUPPORT EMAIL]">Contact</a>',
                            f'<a href="mailto:{email}">Contact</a>' if email else '<a href="Support.dc.html#contact">Contact</a>')
    if design == "Features.dc.html" and not CFG["appStoreURL"]:
        page = must(page, '<a class="btn btn-primary" href="Main.dc.html#download">Download on the App Store</a>',
                    '<a class="btn btn-primary" href="Support.dc.html#beta">Join the Beta</a>', design)
    if design == "Support.dc.html":
        if email:
            page = page.replace("mailto:[SUPPORT EMAIL]", f"mailto:{email}")
        else:
            page = must(page, '<a class="btn btn-primary" href="mailto:[SUPPORT EMAIL]">Email Support</a>', "", design)
        page = page.replace('<aside class="card"', '<aside id="contact" class="card"', 1)
        if CFG["testflightURL"]:
            page = page.replace("[TESTFLIGHT PUBLIC LINK]", CFG["testflightURL"])
        else:
            page = must(page, '<a class="btn btn-primary" href="[TESTFLIGHT PUBLIC LINK]">Join the Beta on TestFlight</a>',
                        '<span class="btn btn-outline" style="cursor:default;color:#979D97">Public Beta Link Coming Soon</span>', design)
        page = must(page, "[LATEST BUILDS]", latest_builds(), design)
    if design == "Legal.dc.html":
        page = page.replace("[DATE]", html.escape(CFG["privacyUpdated"]))
        contact = (f'{html.escape(CFG["publisher"])} · {contact_link()}' if email
                   else f'{html.escape(CFG["publisher"])} · In the app: Settings, About Amaviro, Contact Support.')
        page = must(page, f"<p>{html.escape(CFG['publisher'])}, [ADDRESS] · <a href=\"mailto:[SUPPORT EMAIL]\">[SUPPORT EMAIL]</a></p>",
                    f"<p>{contact}</p>", design)
    discord, reddit = CFG.get("discordURL"), CFG.get("redditURL")
    if design == "Support.dc.html" and (discord or reddit):
        buttons = (f'<a class="btn btn-outline" href="{discord}">Ask on Discord</a>' if discord else "") + \
                  (f'<a class="btn btn-outline" href="{reddit}">Ask on Reddit</a>' if reddit else "")
        page = must(page, '<span style="font-size:13px;color:#808781">Usually answered within',
                    f'<div style="display:flex;flex-wrap:wrap;gap:10px">{buttons}</div>\n      '
                    '<span style="font-size:13px;color:#808781">Usually answered within', design)
    left = re.findall(r"\[[A-Z][A-Z ]+\]", page)
    if left: sys.exit(f"{design}: placeholders left: {sorted(set(left))}")
    return page


# MARK: The site's look on every page

# The Home page (the night city) sets the look: its header, colours and footer go on every other page too, so moving
# between Home and Support feels like one site. Links in the header lead back to Home's sections.
NAV_LINKS = [("Sports", "/#sports"), ("Fix It", "/#fixit"), ("Watching", "/#watch"), ("Widgets", "/#widgets"),
             ("Plus", "/plus/"), ("Support", "/support/")]

CHROME_CSS = """<style>
:root{--bg:#05080a;--ink:#EDEBE5;--mute:#A3A9A2;--line:rgba(237,235,229,.13);--card:rgba(9,13,11,.92);--g:#52CD86}
body{background:radial-gradient(ellipse at 60% 0%,#0f1a22 0%,#05080a 70%) fixed;color:var(--ink)}
.site-nav{position:sticky;top:0;z-index:50;display:flex;align-items:center;gap:20px;padding:14px max(4vw,16px);background:rgba(5,8,10,.78);-webkit-backdrop-filter:blur(12px);backdrop-filter:blur(12px);border-bottom:1px solid var(--line)}
.site-nav .brand{display:flex;align-items:center;gap:10px;font-weight:600;font-size:19px;color:var(--ink);text-decoration:none}
.site-nav canvas{width:38px;height:38px;filter:drop-shadow(0 0 8px rgba(82,205,134,.45))}
.site-nav .links{display:flex;gap:22px;font-size:14.5px;flex:0 1 auto;justify-content:flex-start}
.site-nav .links a{color:#B3B9B2;text-decoration:none;padding:0;background:none;opacity:1;font-size:14.5px;font-weight:400;border-radius:0}
.site-nav .links a:hover,.site-nav .links a.on{color:var(--g);background:none}
.site-nav .navcta{margin-left:auto;display:inline-flex;align-items:center;min-height:40px;padding:8px 16px;font-size:14px;font-weight:600;border-radius:999px;text-decoration:none;color:var(--g);background:rgba(82,205,134,.1);border:1px solid rgba(82,205,134,.35);white-space:nowrap}
.site-nav .navcta:hover{background:rgba(82,205,134,.2);color:var(--g)}
@media (max-width:860px){.site-nav{flex-wrap:wrap;row-gap:8px}.site-nav .links{order:3;flex:1 0 100%;margin:0;padding:2px 0;overflow-x:auto;scrollbar-width:none;gap:18px;-webkit-mask-image:linear-gradient(90deg,#000 88%,transparent);mask-image:linear-gradient(90deg,#000 88%,transparent)}.site-nav .links a{white-space:nowrap}}
.card{background:var(--card);border:1px solid var(--line);border-radius:20px}
.btn{border-radius:14px}
.btn-primary{background:var(--ink)}
.site-foot{position:relative;padding:30px max(5vw,16px) 40px;font-size:13px;color:#7c827c;background:rgba(5,8,10,.92);border-top:1px solid var(--line);display:flex;flex-wrap:wrap;gap:16px;justify-content:space-between}
.site-foot a{color:#A3A9A2;text-decoration:none}.site-foot a:hover{color:var(--g)}
.site-foot .fl{display:flex;gap:18px;flex-wrap:wrap}
.site-city{position:fixed;inset:-5%;z-index:0;pointer-events:none;background:#05080a url(/assets/city-night.jpg) center/cover no-repeat;opacity:.6;animation:cityDrift 80s ease-in-out infinite alternate;will-change:transform}
.site-shade{position:fixed;inset:0;z-index:0;pointer-events:none;background:linear-gradient(90deg,rgba(5,8,10,.95) 0%,rgba(5,8,10,.86) 42%,rgba(5,8,10,.6) 72%,rgba(5,8,10,.45) 100%),linear-gradient(180deg,rgba(5,8,10,.25) 0%,rgba(5,8,10,0) 30%,rgba(5,8,10,.7) 100%)}
.site-page{position:relative;z-index:1}
@keyframes cityDrift{from{transform:scale(1.04) translate(-1.2%,.6%)}to{transform:scale(1.1) translate(1.4%,-.8%)}}
@media (max-width:860px){.site-city{background-image:url(/assets/city-night-small.jpg);opacity:.5}.site-shade{background:linear-gradient(180deg,rgba(5,8,10,.7) 0%,rgba(5,8,10,.88) 45%,rgba(5,8,10,.95) 100%)}}
@media (prefers-reduced-motion:reduce){.site-city{animation:none}}
</style>"""

CITY_JS = """<script>
// The city behind the page leans a little towards the pointer, as if you were flying over it (still for reduced motion).
(() => {
  const c = document.querySelector('.site-city'); if (!c || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  let raf = 0;
  addEventListener('pointermove', (e) => { if (raf) return; raf = requestAnimationFrame(() => { raf = 0;
    c.style.translate = `${(e.clientX / innerWidth - .5) * -18}px ${(e.clientY / innerHeight - .5) * -12}px`; }); }, { passive: true });
  c.style.transition = 'translate 1.2s ease-out';
})();
</script>"""

LOGO_JS = """<script>
// The logo: the Amaviro letter globe, small As on a slowly turning sphere (as on Home; never any text over it).
(() => {
  const c = document.getElementById('logoGlobe'); if (!c) return;
  const g = c.getContext('2d'), N = 64, pts = [], still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  for (let i = 0; i < N; i++) { const y = 1 - 2 * (i + 0.5) / N, r = Math.sqrt(1 - y * y), t = i * 2.39996; pts.push([Math.cos(t) * r, y, Math.sin(t) * r]); }
  let a = 0, last = 0;
  const draw = (now) => {
    if (!document.hidden && now - last > 40) { last = now; a += still ? 0 : 0.02;
      g.clearRect(0, 0, 68, 68); g.textAlign = 'center'; g.textBaseline = 'middle';
      const tilt = 0.35, list = pts.map(([x, y, z]) => { const x1 = x * Math.cos(a) + z * Math.sin(a), z1 = -x * Math.sin(a) + z * Math.cos(a);
        return [x1, y * Math.cos(tilt) - z1 * Math.sin(tilt), y * Math.sin(tilt) + z1 * Math.cos(tilt)]; }).sort((p, q) => p[2] - q[2]);
      for (const [x, y, z] of list) { const d = (z + 1) / 2;
        g.font = `600 ${(5 + d * 6).toFixed(1)}px 'Geist Mono', monospace`; g.globalAlpha = 0.15 + d * 0.85;
        g.fillStyle = d > 0.55 ? '#7fe0a8' : '#2f8a57'; g.fillText('A', 34 + x * 28, 34 + y * 28); }
      g.globalAlpha = 1; }
    requestAnimationFrame(draw);
  };
  requestAnimationFrame(draw);
})();
</script>"""

def community_links():
    """Discord and Reddit, wherever the site lists its links."""
    out = []
    if CFG.get("discordURL"): out.append(f'<a href="{CFG["discordURL"]}">Discord</a>')
    if CFG.get("redditURL"): out.append(f'<a href="{CFG["redditURL"]}">Reddit</a>')
    return "".join(out)

def site_nav(address):
    links = "".join(f'<a class="on" aria-current="page" href="{h}">{t}</a>' if h == address else f'<a href="{h}">{t}</a>' for t, h in NAV_LINKS)
    return ('<header class="site-nav">\n'
            '    <a class="brand" href="/" aria-label="Amaviro home"><canvas id="logoGlobe" width="68" height="68" aria-hidden="true"></canvas>amaviro</a>\n'
            f'    <nav class="links" aria-label="Main">{links}</nav>\n'
            '    <a class="navcta" href="/#get">Get Amaviro</a>\n'
            '  </header>')

def site_footer():
    return ('<footer class="site-foot">\n'
            f'    <div style="max-width:560px">© 2026 {html.escape(CFG["publisher"])} · Amaviro is a video player. It doesn\'t include or sell any channels or streams, and isn\'t linked to any TV provider.</div>\n'
            '    <div class="fl"><a href="/privacy/">Privacy Policy</a><a href="/privacy/#terms">Terms of Use</a><a href="/features/">Features</a>'
            f'<a href="/support/">Support</a>{community_links()}</div>\n'
            '  </footer>')

def chrome(page, address, file):
    """The old design's band, header and footer give way to Home's look."""
    page, n = re.subn(r'\s*<!-- Band:[^>]*-->\s*<div aria-hidden="true" style="position:absolute;left:0;right:0;top:0;height:[^"]*"></div>', "\n", page, count=1)
    if n != 1: sys.exit(f"{file}: the colour band wasn't found")
    page, n = re.subn(r'<header class="hdr">.*?</header>', lambda m: site_nav(address), page, count=1, flags=re.S)
    if n != 1: sys.exit(f"{file}: the header wasn't found")
    page, n = re.subn(r'<footer class="nav".*?</footer>', lambda m: site_footer(), page, count=1, flags=re.S)
    if n != 1: sys.exit(f"{file}: the footer wasn't found")
    page = page.replace('<div style="font-family:\'TASA Orbiter\'', '<div class="site-page" style="font-family:\'TASA Orbiter\'', 1)
    # The night city behind every page: Home's city, as a still (static/assets/city-night.jpg) that drifts slowly.
    return ('<div class="site-city" aria-hidden="true"></div><div class="site-shade" aria-hidden="true"></div>\n'
            + page.replace("color:#EDEBE5;background:#080B08;min-height:100%", "color:#EDEBE5;min-height:100%", 1))

# MARK: Latest builds

def latest_builds():
    """The Support page's cards for the newest Apple and Android betas (site.json, kept current by tools/announce.py)."""
    def card(label, b, extra):
        items = "".join(f"<li>{html.escape(x)}</li>" for x in b["items"])
        when = f'<span style="font-size:13px;color:#808781">{html.escape(b["date"])}</span>' if b.get("date") else ""
        return ('<div class="card" style="padding:26px;display:flex;flex-direction:column;gap:12px">\n'
                f'        <span style="display:flex;align-items:center;justify-content:space-between"><span class="lbl">{label}</span>'
                f'<span class="mono" style="font-size:12px;color:#EDEBE5;border:1px solid #2C322D;padding:3px 8px">BETA {b["number"]}</span></span>\n'
                f'        <ul style="margin:0;padding-left:18px;display:flex;flex-direction:column;gap:6px;font-size:15px;line-height:1.5;color:#EDEBE5">{items}</ul>\n'
                f'        {extra}{when}\n      </div>')
    out = []
    if CFG.get("latestBeta"):
        tf = f'<a href="{CFG["testflightURL"]}" style="font-size:15px">Get it on TestFlight</a>' if CFG.get("testflightURL") else ""
        out.append(card("Latest Apple beta", CFG["latestBeta"], tf))
    if CFG.get("latestAndroid"):
        out.append(card("Latest Android beta", CFG["latestAndroid"],
                        '<span style="font-size:15px;line-height:1.5;color:#979D97">Downloader code <span class="mono">1860408</span> (64-bit) or '
                        '<span class="mono">4428276</span> (32-bit).</span>'))
    return "\n      ".join(out)

# MARK: Building a page

def build(design, address):
    src = open(os.path.join(ROOT, "design", design), encoding="utf-8").read()
    data = page_data(os.path.join(ROOT, "design", design))
    title = re.search(r"<title>(.*?)</title>", src, re.S).group(1).strip()
    helmet = re.search(r"<helmet>(.*?)</helmet>", src, re.S).group(1)
    body = re.search(r"</helmet>(.*?)</x-dc>", src, re.S).group(1)
    body = body.replace('onClick="{{t.pick}}"', 'data-tab="{{t.id}}" data-device="{{t.device}}" type="button"')
    tour_current = (data.get("current") or {}).get("id")
    page = render(body, data, tour_current)
    script = ""
    if design == "Main.dc.html":
        helmet = helmet.replace("</style>", TOUR_CSS + "</style>", 1)
        globe = method_source(re.search(r'data-dc-script[^>]*>(.*?)</script>', src, re.S).group(1), "startGlobe")
        script = TOUR_JS + "\n<script>\n// The letter globe, as in the app: drag to spin.\n(() => { const o = {\n" + globe + "\n}; o.startGlobe(); })();\n</script>"
    page = fix_links(chrome(fill(page, design), address, design))
    script += LOGO_JS + CITY_JS
    helmet = fix_links(helmet)
    url = f"https://{DOMAIN}{address}"
    desc = html.escape(CFG["description"])
    head = f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(html.unescape(title))}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{url}">
<meta name="theme-color" content="#080B08">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Amaviro">
<meta property="og:title" content="{html.escape(html.unescape(title))}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="https://{DOMAIN}/assets/logo-512.png">
<meta name="twitter:card" content="summary">
{helmet.strip()}
{CHROME_CSS}
<style>html{{scroll-padding-top:84px}}@media (max-width:720px){{html{{scroll-padding-top:112px}}}}</style>
</head>
<body>
"""
    return head + page.strip() + "\n" + script + "\n</body>\n</html>\n"

CITY = "Home.city.html"

def build_city():
    """The Home page: the 3D night city (design/Home.city.html), one file with its own styles and script.
    three.js is served from this site (/assets/three/), so a visit asks nothing of another server but the fonts."""
    page = open(os.path.join(ROOT, "design", CITY), encoding="utf-8").read()
    page = must(page, '"three":"https://cdn.jsdelivr.net/npm/three@0.169.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.169.0/examples/jsm/"',
                '"three":"/assets/three/three.module.min.js","three/addons/":"/assets/three/addons/"', CITY)
    page = must(page, '<a href="#plus">Plus</a><a href="#faq">Support</a>', '<a href="#plus">Plus</a><a href="/support/">Support</a>', CITY)
    page = must(page, '<a href="#top">Privacy Policy</a><a href="#top">Terms of Use</a><a href="#faq">Support</a>',
                '<a href="/privacy/">Privacy Policy</a><a href="/privacy/#terms">Terms of Use</a><a href="/features/">Features</a><a href="/support/">Support</a>' + community_links(), CITY)
    page = page.replace("https://testflight.apple.com/join/N3fmKE4F", CFG["testflightURL"])
    page = must(page, '<html lang="en">', '<html lang="en-GB">', CITY)
    title = re.search(r"<title>(.*?)</title>", page, re.S).group(1).strip()
    url, desc = f"https://{DOMAIN}/", html.escape(CFG["description"])
    meta = f"""<meta name="description" content="{desc}">
<link rel="canonical" href="{url}">
<meta name="theme-color" content="#05080A">
<link rel="icon" type="image/png" sizes="32x32" href="/assets/logo-32.png">
<link rel="apple-touch-icon" href="/assets/logo-180.png">
<link rel="modulepreload" href="/assets/three/three.module.min.js">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Amaviro">
<meta property="og:title" content="{html.escape(html.unescape(title))}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="https://{DOMAIN}/assets/logo-512.png">
<meta name="twitter:card" content="summary">
"""
    return must(page, "</title>\n", "</title>\n" + meta, CITY)

def write(rel, text):
    path = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w", encoding="utf-8").write(text)

def main():
    built = {}
    for design, rel, address in PAGES:
        # The 3D city is the Home page now; Main.dc.html stays only as the old design.
        built[design] = build_city() if design == "Main.dc.html" else build(design, address)
        write(rel, built[design])
        print(f"{address:12} {len(built[design]) // 1024} KB")
    # /terms: the Terms of Use are part of the privacy page.
    write("terms/index.html", f'<!doctype html><meta charset="utf-8"><title>Terms of Use · Amaviro</title>'
          f'<meta http-equiv="refresh" content="0; url=/privacy/#terms"><link rel="canonical" href="https://{DOMAIN}/privacy/#terms">'
          f'<a href="/privacy/#terms">Terms of Use</a>\n')
    # Not found: the Support page's look, with a short message.
    sup = built["Support.dc.html"]
    a, b = sup.index("</header>") + len("</header>"), sup.index("<footer")
    missing = ('\n  <section style="position:relative;max-width:1200px;margin:0 auto;padding:96px 24px 140px;display:flex;flex-direction:column;gap:18px">\n'
               '    <span class="lbl" style="color:#EDEBE5">Not found</span>\n'
               '    <h1 style="margin:0;font-size:56px;line-height:1.05;letter-spacing:-.025em;font-weight:700">This page isn\'t here.</h1>\n'
               '    <p style="margin:0;font-size:19px;line-height:1.5;max-width:560px">It may have moved. Try the home page, or Support.</p>\n'
               '    <div style="display:flex;flex-wrap:wrap;gap:12px;padding-top:8px"><a class="btn btn-primary" href="/">Home</a>'
               '<a class="btn btn-outline" href="/support/">Support</a></div>\n  </section>\n\n  ')
    write("404.html", (sup[:a] + missing + sup[b:]).replace("<title>Amaviro — Support</title>", "<title>Not Found · Amaviro</title>")
          .replace('<a class="on" aria-current="page" ', "<a "))
    src_assets = os.path.join(ROOT, "static/assets")
    for here, _, files in os.walk(src_assets):
        for f in files:
            rel = os.path.relpath(os.path.join(here, f), src_assets)
            os.makedirs(os.path.dirname(os.path.join(OUT, "assets", rel)), exist_ok=True)
            open(os.path.join(OUT, "assets", rel), "wb").write(open(os.path.join(here, f), "rb").read())
    write("CNAME", DOMAIN + "\n")
    write(".nojekyll", "")
    write("robots.txt", f"User-agent: *\nAllow: /\nSitemap: https://{DOMAIN}/sitemap.xml\n")
    urls = "".join(f"  <url><loc>https://{DOMAIN}{a}</loc></url>\n" for _, _, a in PAGES)
    write("sitemap.xml", f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n')
    print("Built into docs/")

main()
