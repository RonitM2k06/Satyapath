"""Satyapath design system: tokens (colours, type scale, spacing, radius, shadows) and the global CSS.

One place for every visual decision. Pages never hard-code colours or sizes: they use `components` or the CSS classes
defined here (`sp-*`). The look follows the team's own HTML prototype: a dark blue console with thin lines and one
blue for actions; red, amber and green are only for results. CSS_CONSOLE is the structure, CSS_GLOW the light on top of it.
"""
from __future__ import annotations

import streamlit as st

VERSION = "0.1"

# ---- palette -----------------------------------------------------------------------------------------------------------
NAVY_950, NAVY_900, NAVY_800, NAVY_700 = "#070D1B", "#0B152B", "#14233F", "#1C3C7A"
ACCENT, ACCENT_600, ACCENT_100, ACCENT_50 = "#3B7CFF", "#74C7FF", "#25507F", "#0F2542"
PAPER, WHITE, LINE = "#080F1F", "#101C36", "#223558"          # WHITE is the card colour
INK = {50: "#131C2B", 100: "#1A2535", 200: "#243044", 300: "#3A4961", 400: "#6C7B93", 500: "#94A1B5", 600: "#B3BECD",
       700: "#C9D1DC", 800: "#DDE3EA", 900: "#F2F5F8"}          # 50 = quiet surface ... 900 = strongest text
# semantic verdict colours: (solid, tint background, tint border)
VERDICT = {
    "Consistent": ("#4FBF8B", "#11271F", "#245A43"),
    "Needs review": ("#E3A63B", "#2A2112", "#644C1E"),
    "Strong signs of tampering": ("#F0686B", "#2D1519", "#74313A"),
    "Not analysed": ("#94A1B5", "#1A2331", "#36445A"),
}
SEVERITY = {  # finding severity from its 0-1 score: (label, solid, tint)
    "high": ("High", "#F0686B", "#2D1519"), "medium": ("Medium", "#E3A63B", "#2A2112"),
    "low": ("Low", "#8AB4F8", "#162238"), "info": ("Info", "#94A1B5", "#1A2331"),
}

# ---- scales ---------------------------------------------------------------------------------------------------------------
SPACE = {1: 4, 2: 8, 3: 16, 4: 24, 5: 32}
RADIUS_CARD, RADIUS_CONTROL = 8, 6
FONT = '"IBM Plex Sans", "Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, Roboto, sans-serif'
MONO = '"IBM Plex Mono", ui-monospace, "Cascadia Code", "SF Mono", Consolas, monospace'
TYPE = {"title": (32, 700), "section": (18, 650), "body": (14, 400), "caption": (12, 500)}



def _root() -> str:
    v = {f"--navy-{k}": c for k, c in (("950", NAVY_950), ("900", NAVY_900), ("800", NAVY_800), ("700", NAVY_700))}
    v.update({"--accent": ACCENT, "--accent-600": ACCENT_600, "--accent-100": ACCENT_100, "--accent-50": ACCENT_50,
              "--paper": PAPER, "--white": WHITE, "--line": LINE, "--font": FONT, "--mono": MONO,
              "--r-card": f"{RADIUS_CARD}px", "--r-ctl": f"{RADIUS_CONTROL}px",
              "--shadow-sm": "none", "--shadow-md": "none"})
    v.update({f"--ink-{k}": c for k, c in INK.items()})
    v.update({f"--sp-{k}": f"{px}px" for k, px in SPACE.items()})
    for name, (px, w) in TYPE.items():
        v[f"--fs-{name}"], v[f"--fw-{name}"] = f"{px}px", str(w)
    for name, (solid, tint, border) in VERDICT.items():
        key = {"Consistent": "ok", "Needs review": "warn", "Strong signs of tampering": "bad", "Not analysed": "none"}[name]
        v[f"--{key}"], v[f"--{key}-bg"], v[f"--{key}-line"] = solid, tint, border
    ext = "U+0100-024F,U+20A0-20C0"         # the rupee sign is in the second file
    face = "".join(f"@font-face{{font-family:'IBM Plex {fam}';src:url('/app/static/fonts/ibm-plex-{fam.lower()}-{part}-{w}-normal.woff2') format('woff2');font-weight:{w};font-display:swap" + (f";unicode-range:{ext}" if part == "latin-ext" else "") + "}"
                   for fam, weights, parts in (("Sans", (400, 500, 600, 700), ("latin", "latin-ext")), ("Mono", (400, 600), ("latin",))) for w in weights for part in parts)
    return face + ":root{" + ";".join(f"{k}:{val}" for k, val in v.items()) + "}"


CSS_STATIC = r"""
html, body, .stApp, [data-testid="stAppViewContainer"], button, input, textarea, select { font-family: var(--font) !important; }
.stApp { background: var(--paper); color: var(--ink-900); font-size: var(--fs-body); }
code, pre, .sp-mono { font-family: var(--mono) !important; }
.ms { font-family: "Material Symbols Rounded"; font-weight: 400; font-style: normal; line-height: 1; letter-spacing: normal;
      text-transform: none; display: inline-block; white-space: nowrap; font-feature-settings: "liga"; -webkit-font-smoothing: antialiased;
      font-size: 18px; vertical-align: -4px; }

/* ---- chrome: hide Streamlit's own menu/footer, tighten padding ---- */
#MainMenu, footer, [data-testid="stToolbarActions"], [data-testid="stAppDeployButton"], [data-testid="stMainMenu"], [data-testid="stDecoration"], [data-testid="stStatusWidget"], .stDeployButton { display: none !important; visibility: hidden; }
header[data-testid="stHeader"] { background: transparent; height: 2.5rem; }
/* the button that brings the sidebar back sits inside the toolbar, so the toolbar itself must stay */
[data-testid="stExpandSidebarButton"] { display: inline-flex !important; visibility: visible !important; position: fixed; top: 4px; left: 4px; z-index: 1000; background: var(--navy-700) !important; border: 1px solid #3B7CFF !important; border-radius: 6px; }
[data-testid="stExpandSidebarButton"] * { color: #fff !important; }
[data-testid="stMainBlockContainer"], .block-container { padding: 0.6rem 2.25rem 3rem 2.25rem !important; max-width: 1440px; }
[data-testid="stVerticalBlock"] { gap: var(--sp-3) !important; }
[data-testid="stMarkdownContainer"] { width: 100%; }
h1, h2, h3, h4 { color: var(--ink-900); letter-spacing: -0.01em; }
.stMarkdown p { margin-bottom: 0; }
hr { border-color: var(--line); margin: var(--sp-3) 0; }
a { color: var(--accent-600); }
* { scrollbar-width: thin; scrollbar-color: var(--ink-300) transparent; }

/* ---- sidebar ---- */
[data-testid="stSidebar"][aria-expanded="true"] { min-width: 272px; max-width: 272px; }
[data-testid="stSidebar"] { background: var(--navy-900); border-right: 1px solid var(--navy-800); }
[data-testid="stSidebar"] [data-testid="stSidebarContent"] { padding: 0; }
[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] { padding: 0; }
[data-testid="stSidebar"] [data-testid="stSelectbox"], [data-testid="stSidebar"] [data-testid="stTextInput"] { padding: 0 20px; }
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: 10px !important; }
[data-testid="stSidebarHeader"] { height: 2.4rem; padding: 0.6rem 0.8rem 0 0.8rem; }
[data-testid="stSidebar"] * { color: #CBD5E1; }
[data-testid="stSidebar"] label p, [data-testid="stSidebar"] [data-testid="stWidgetLabel"] p { font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: #8EA0BA !important; font-weight: 600; }
[data-testid="stSidebar"] [data-testid="stTextInputRootElement"], [data-testid="stSidebar"] [data-testid="stSelectbox"] > div > div {
    background: rgba(255,255,255,.07) !important; border: 1px solid rgba(255,255,255,.16) !important; border-radius: var(--r-ctl) !important; }
[data-testid="stSidebar"] input { background: transparent !important; color: #F8FAFC !important; -webkit-text-fill-color: #F8FAFC; }
[data-testid="stSidebar"] input::placeholder { color: #7D90AB !important; -webkit-text-fill-color: #7D90AB; }
[data-testid="stSidebar"] [data-testid="stSelectbox"] svg { fill: #CBD5E1; }
.sp-brand { display: flex; align-items: center; gap: 12px; padding: 4px 20px 18px 20px; }
.sp-brand .mark { width: 36px; height: 36px; border-radius: 10px; background: var(--accent); display: grid; place-items: center; box-shadow: 0 2px 8px rgba(242,140,40,.35); }
.sp-brand .name { color: #fff; font-weight: 700; letter-spacing: .16em; font-size: 15px; line-height: 1.1; }
.sp-brand .tag { color: #8EA0BA; font-size: 12px; letter-spacing: .01em; }
.sp-navgroup { color: #7D90AB; font-size: 11px; letter-spacing: .12em; text-transform: uppercase; font-weight: 600; padding: 4px 20px 2px 20px; margin: 12px 0 6px 0; }
[data-testid="stSidebar"] [data-testid="stPageLink"] { padding: 0 12px; }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] { padding: 8px 12px; border-radius: var(--r-ctl); border-left: 3px solid transparent; transition: background .12s; }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover { background: rgba(255,255,255,.07); }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] p { color: #D5DEEA; font-size: 14px; font-weight: 500; }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"][aria-current="page"] { background: rgba(242,140,40,.14); border-left-color: var(--accent); }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"][aria-current="page"] p, [data-testid="stSidebar"] [data-testid="stPageLink-NavLink"][aria-current="page"] span { color: #fff !important; font-weight: 650; }
.sp-user { display: flex; align-items: center; gap: 12px; margin: 22px 20px 8px 20px; padding: 10px 12px; border-radius: 10px; background: rgba(255,255,255,.06); border: 1px solid rgba(255,255,255,.1); }
.sp-user .av { width: 34px; height: 34px; border-radius: 50%; background: var(--accent); color: var(--navy-950) !important; font-weight: 700; display: grid; place-items: center; font-size: 13px; flex: none; }
.sp-user .who { display: flex; flex-direction: column; line-height: 1.25; min-width: 0; }
.sp-user .who b { color: #F1F5F9; font-size: 13.5px; font-weight: 650; }
.sp-user .who span { color: #8EA0BA; font-size: 11.5px; }
[data-testid="stSidebar"] .stButton { padding: 0 20px; }
.sp-sidefoot { position: relative; margin: 28px 20px 18px 20px; padding-top: 14px; border-top: 1px solid rgba(255,255,255,.1); font-size: 12px; color: #8EA0BA; line-height: 1.5; }
.sp-sidefoot b { color: #E2E8F0; font-weight: 600; }
.sp-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; background: #34D399; margin-right: 6px; box-shadow: 0 0 0 3px rgba(52,211,153,.18); }

/* ---- page header ---- */
.sp-topbar { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); padding: 10px 0 14px 0; border-bottom: 1px solid var(--line); margin-bottom: var(--sp-4); flex-wrap: wrap; }
.sp-crumb { display: flex; align-items: center; gap: 10px; color: var(--ink-500); font-size: 14px; }
.sp-crumb b { color: var(--ink-900); font-weight: 600; }
.sp-crumb .logo { width: 22px; height: 22px; border-radius: 6px; background: var(--navy-900); display: grid; place-items: center; }
.sp-crumb .sep { color: var(--ink-300); }
.sp-pill { display: inline-flex; align-items: center; gap: 6px; background: var(--accent-50); color: #8A4A05; border: 1px solid var(--accent-100); font-weight: 650; font-size: 12px; padding: 5px 12px; border-radius: 999px; white-space: nowrap; }
.sp-title { padding: 0 !important; font-size: var(--fs-title); font-weight: var(--fw-title); line-height: 1.15; letter-spacing: -0.02em; margin: 0; color: var(--ink-900); }
.sp-sub { color: var(--ink-500); font-size: 15px; margin: 6px 0 22px 0; max-width: 70ch; }
.sp-section { font-size: var(--fs-section); font-weight: var(--fw-section); margin: var(--sp-4) 0 var(--sp-1) 0; color: var(--ink-900); display: flex; align-items: baseline; justify-content: space-between; }
.sp-section small { font-size: 13px; font-weight: 450; color: var(--ink-500); }
.sp-caption { font-size: var(--fs-caption); color: var(--ink-500); }

/* ---- cards ---- */
[data-testid="stVerticalBlockBorderWrapper"] { background: var(--white); border: 1px solid var(--line) !important; border-radius: var(--r-card) !important; box-shadow: var(--shadow-sm); padding: 4px 6px; }
[data-testid="stVerticalBlockBorderWrapper"] [data-testid="stVerticalBlockBorderWrapper"] { box-shadow: none; background: var(--ink-50); }
.sp-card { background: var(--white); border: 1px solid var(--line); border-radius: var(--r-card); box-shadow: var(--shadow-sm); padding: var(--sp-3) 18px; }
.sp-card h4 { margin: 0 0 6px 0; font-size: 15px; font-weight: 650; }
.sp-hero { margin-bottom: var(--sp-3); background: linear-gradient(120deg, var(--navy-900) 0%, var(--navy-700) 100%); border-radius: var(--r-card); padding: 28px 32px; color: #fff; position: relative; overflow: hidden; box-shadow: var(--shadow-md); }
.sp-hero:after { content: ""; position: absolute; right: -60px; top: -60px; width: 260px; height: 260px; border-radius: 50%; background: radial-gradient(circle, rgba(242,140,40,.45), rgba(242,140,40,0) 70%); }
.sp-hero h2 { color: #fff; font-size: 26px; margin: 0 0 8px 0; letter-spacing: -0.02em; }
.sp-hero p { color: #C9D6E8; font-size: 15px; max-width: 62ch; margin: 0; line-height: 1.55; }
.sp-hero .chips { margin-top: 16px; display: flex; gap: 8px; flex-wrap: wrap; position: relative; z-index: 1; }
.sp-hero .chips span { background: rgba(255,255,255,.1); border: 1px solid rgba(255,255,255,.18); color: #E6EEF9; padding: 4px 12px; border-radius: 999px; font-size: 12.5px; }

/* ---- stat strip ---- */
.sp-stats { display: flex; background: var(--white); border: 1px solid var(--line); border-radius: var(--r-card); box-shadow: var(--shadow-sm); overflow: hidden; flex-wrap: wrap; }
.sp-stat { flex: 1 1 170px; padding: 16px 20px; border-right: 1px solid var(--line); min-width: 150px; }
.sp-stat:last-child { border-right: 0; }
.sp-stat .top { display: flex; justify-content: space-between; align-items: center; color: var(--ink-500); font-size: 13px; }
.sp-stat .val { font-size: 30px; font-weight: 700; letter-spacing: -0.02em; margin-top: 6px; color: var(--ink-900); line-height: 1.1; }
.sp-stat .sub { font-size: 12px; color: var(--ink-500); margin-top: 2px; }
.sp-stat.ok .ms { color: var(--ok); } .sp-stat.warn .ms { color: var(--warn); } .sp-stat.bad .ms { color: var(--bad); } .sp-stat.accent .ms { color: var(--accent-600); } .sp-stat.navy .ms { color: var(--navy-700); }

/* ---- badges, chips, bars ---- */
.sp-badge { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 650; border: 1px solid; white-space: nowrap; }
.sp-badge i { width: 7px; height: 7px; border-radius: 50%; display: inline-block; background: currentColor; }
.sp-badge.ok { color: var(--ok); background: var(--ok-bg); border-color: var(--ok-line); }
.sp-badge.warn { color: var(--warn); background: var(--warn-bg); border-color: var(--warn-line); }
.sp-badge.bad { color: var(--bad); background: var(--bad-bg); border-color: var(--bad-line); }
.sp-badge.none { color: var(--none); background: var(--none-bg); border-color: var(--none-line); }
.sp-conf { color: var(--ink-500); font-size: 12px; margin-left: 6px; }
.sp-chip { display: inline-grid; place-items: center; min-width: 22px; height: 22px; padding: 0 5px; border-radius: 6px; font-size: 11.5px; font-weight: 700; border: 1px solid var(--line); color: var(--ink-400); background: var(--ink-50); margin-right: 4px; }
.sp-chip.ok { color: var(--ok); background: var(--ok-bg); border-color: var(--ok-line); }
.sp-chip.warn { color: var(--warn); background: var(--warn-bg); border-color: var(--warn-line); }
.sp-chip.bad { color: var(--bad); background: var(--bad-bg); border-color: var(--bad-line); }
.sp-chip.run { color: var(--accent-600); background: var(--accent-50); border-color: var(--accent-100); animation: sp-pulse 1s ease-in-out infinite; }
.sp-chip.pend { color: var(--ink-400); background: var(--ink-50); }
.sp-chip.wide { padding: 0 10px; font-weight: 600; }
@keyframes sp-pulse { 0%,100% { box-shadow: 0 0 0 0 rgba(242,140,40,.45); } 50% { box-shadow: 0 0 0 5px rgba(242,140,40,0); } }
.sp-bar { display: flex; align-items: center; gap: 10px; min-width: 120px; }
.sp-bar .track { flex: 1; height: 8px; border-radius: 999px; background: var(--ink-100); overflow: hidden; }
.sp-bar .fill { height: 100%; border-radius: 999px; }
.sp-bar .num { font-weight: 650; font-size: 13px; width: 28px; text-align: right; font-variant-numeric: tabular-nums; }
.sp-pillhash { display: inline-flex; align-items: flex-start; gap: 8px; word-break: break-all; background: var(--ink-100); border: 1px solid var(--line); border-radius: 8px; padding: 4px 10px; font-family: var(--mono); font-size: 12px; color: var(--ink-700); max-width: 100%; }
.sp-pillhash b { white-space: nowrap; padding-top: 1px; font-family: var(--font); font-size: 10.5px; letter-spacing: .08em; color: var(--ink-500); font-weight: 650; }
.sp-status { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 500; }
.sp-status i { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }

/* ---- table rows (Triage) ---- */
.sp-th { display: grid; align-items: center; color: var(--ink-500); font-size: 12px; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; padding: 0 4px 6px 4px; }
.sp-thumb { width: 52px; height: 52px; border-radius: 8px; object-fit: cover; object-position: top; border: 1px solid var(--line); background: var(--ink-100); display: block; }
.sp-fname { font-weight: 620; color: var(--ink-900); font-size: 14px; word-break: break-all; line-height: 1.25; }
.sp-fsub { color: var(--ink-500); font-size: 12px; margin-top: 2px; }

.st-key-rows [data-testid="stVerticalBlock"] { gap: 0; }
.st-key-rows [data-testid="stHorizontalBlock"] { padding: 10px 4px; border-bottom: 1px solid var(--ink-100); align-items: center; }
.st-key-rows [data-testid="stHorizontalBlock"]:hover { background: var(--ink-50); }
.st-key-rows [data-testid="stHorizontalBlock"]:last-child { border-bottom: 0; }

[data-testid="stHorizontalBlock"]:has(.st-key-viewer) { align-items: stretch !important; }
[data-testid="stLayoutWrapper"]:has(> .st-key-viewer) { position: sticky; top: 1rem; align-self: flex-start; }

/* ---- findings ---- */
.sp-find { border-left: 4px solid var(--ink-300); padding: 4px 4px 4px 12px; }
.sp-find .head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.sp-find .ttl { font-weight: 650; font-size: 14px; color: var(--ink-900); }
.sp-find .why { color: var(--ink-600); font-size: 13.5px; line-height: 1.5; margin-top: 4px; }
.sp-sev { font-size: 11px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; padding: 2px 8px; border-radius: 6px; }
.sp-modhead { display: flex; align-items: center; gap: 10px; margin: var(--sp-3) 0 var(--sp-1) 0; color: var(--ink-800); font-weight: 650; font-size: 14px; }
.sp-modhead small { color: var(--ink-500); font-weight: 450; }
.sp-decided { font-size: 12px; font-weight: 600; padding: 2px 8px; border-radius: 6px; }

/* ---- gauge + timeline ---- */
.sp-gauge { display: flex; align-items: center; gap: 18px; }
.sp-gauge svg { flex: none; }
.sp-gauge .meta { display: flex; flex-direction: column; gap: 8px; }
.sp-tl { position: relative; margin-left: 8px; padding-left: 22px; border-left: 2px solid var(--line); }
.sp-tl .ev { position: relative; padding: 0 0 16px 0; }
.sp-tl .ev:before { content: ""; position: absolute; left: -30px; top: 3px; width: 12px; height: 12px; border-radius: 50%; background: var(--white); border: 3px solid var(--navy-700); }
.sp-tl .ev.review:before { border-color: var(--accent); } .sp-tl .ev.export:before { border-color: var(--ok); }
.sp-tl .when { color: var(--ink-500); font-size: 12px; } .sp-tl .what { font-weight: 650; font-size: 14px; } .sp-tl .det { color: var(--ink-600); font-size: 13px; }

/* ---- empty state ---- */
.sp-empty { text-align: center; padding: 44px 20px; border: 1.5px dashed var(--ink-300); border-radius: var(--r-card); background: var(--white); }
.sp-empty .ic { width: 54px; height: 54px; margin: 0 auto 12px auto; border-radius: 50%; background: var(--accent-50); color: var(--accent-600); display: grid; place-items: center; }
.sp-empty .ic .ms { font-size: 28px; vertical-align: middle; }
.sp-empty h4 { margin: 0 0 4px 0; font-size: 17px; } .sp-empty p { color: var(--ink-500); margin: 0 auto; max-width: 48ch; font-size: 14px; }

/* ---- upload steps ---- */
.sp-file { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 4px; border-bottom: 1px solid var(--ink-100); }
.sp-file:last-child { border-bottom: 0; }
.sp-file .sp-status, .sp-file .sp-caption { min-width: 84px; }

/* ---- entities ---- */
.sp-ent { display: inline-flex; align-items: center; gap: 6px; background: var(--ink-100); border: 1px solid var(--line); border-radius: 8px; padding: 3px 10px; margin: 0 6px 6px 0; font-size: 13px; color: var(--ink-800); font-family: var(--mono); }
.sp-ent em { font-style: normal; font-family: var(--font); font-size: 11px; font-weight: 700; color: var(--accent-600); }

/* ---- widgets ---- */
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] > button, [data-testid="stBaseButton-secondary"], [data-testid="stBaseButton-primary"] {
    border-radius: var(--r-ctl) !important; font-weight: 600 !important; font-size: 14px !important; padding: 0.45rem 1rem !important; border: 1px solid var(--ink-300); transition: all .12s; }
[data-testid="stBaseButton-secondary"] { background: var(--white); color: var(--ink-800); box-shadow: var(--shadow-sm); }
[data-testid="stBaseButton-secondary"]:hover { border-color: var(--accent); color: var(--accent-600); background: var(--accent-50); }
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] { background: var(--accent) !important; color: var(--navy-950) !important; border: 1px solid var(--accent-600) !important; box-shadow: 0 1px 2px rgba(217,115,13,.35); }
[data-testid="stBaseButton-primary"]:hover, [data-testid="stBaseButton-primaryFormSubmit"]:hover { background: var(--accent-600) !important; color: #fff !important; }
[data-testid="stBaseButton-secondary"]:disabled, [data-testid="stBaseButton-primary"]:disabled { opacity: .45; }
[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"] { background: rgba(255,255,255,.06); color: #E2E8F0; border-color: rgba(255,255,255,.18); }
[data-testid="stSegmentedControl"] button, [data-testid="stBaseButton-segmented_control"], [data-testid="stBaseButton-segmented_controlActive"] { font-weight: 600; font-size: 13.5px; }
[data-testid="stBaseButton-segmented_controlActive"] { background: var(--navy-900) !important; color: #fff !important; border-color: var(--navy-900) !important; }
[data-testid="stBaseButton-pills"], [data-testid="stBaseButton-pillsActive"] { border-radius: 999px; font-size: 13px; font-weight: 600; }
[data-testid="stBaseButton-pillsActive"] { background: var(--navy-900) !important; color: #fff !important; border-color: var(--navy-900) !important; }
.stTabs [data-baseweb="tab-list"] { gap: 20px; border-bottom: 1px solid var(--line); }
.stTabs [data-baseweb="tab"] { font-weight: 600; color: var(--ink-500); padding: 8px 2px; }
.stTabs [aria-selected="true"] { color: var(--ink-900); }
.stTabs [data-baseweb="tab-highlight"] { background: var(--accent); height: 3px; }
[data-testid="stExpander"] { border: 1px solid var(--line) !important; border-radius: var(--r-ctl) !important; background: var(--white); box-shadow: none; }
[data-testid="stExpander"] summary { font-weight: 600; font-size: 13.5px; padding: 8px 12px; }
[data-testid="stFileUploader"] section { border: 2px dashed var(--ink-300); background: var(--ink-50); border-radius: var(--r-card); padding: 38px 20px; transition: all .15s; }
[data-testid="stFileUploaderDropzone"] { min-height: 210px; flex-direction: column; justify-content: center; align-items: center; gap: 12px; text-align: center; }
[data-testid="stFileUploaderDropzoneInstructions"] { flex-direction: column; align-items: center; }
[data-testid="stFileUploader"] section:hover { border-color: var(--accent); background: var(--accent-50); }
[data-testid="stFileUploaderDropzoneInstructions"] span { font-size: 16px; font-weight: 600; color: var(--ink-800); }
[data-testid="stFileUploaderDropzoneInstructions"] small { color: var(--ink-500); }
[data-testid="stTextInput"] input, [data-testid="stTextArea"] textarea, [data-baseweb="select"] > div { border-radius: var(--r-ctl) !important; }
[data-testid="stProgress"] [role="progressbar"] > div > div { background: var(--accent) !important; }
[data-testid="stImage"] img { max-height: 78vh; width: auto; max-width: 100%; object-fit: contain; margin: 0 auto; display: block; border-radius: 8px; border: 1px solid var(--line); }
[data-testid="stDataFrame"] { border: 1px solid var(--line); border-radius: var(--r-ctl); overflow: hidden; }
[data-testid="stAlert"] { border-radius: var(--r-ctl); }
@media (max-width: 1100px) { .sp-event { display: none; } }
@media (max-width: 1400px) { [data-testid="stMainBlockContainer"], .block-container { padding: 0.6rem 1.5rem 2.5rem 1.5rem !important; } .sp-title { font-size: 28px; } }
@media (prefers-reduced-motion: reduce) { * { animation-duration: .01ms !important; transition-duration: .01ms !important; } }
"""


def _menu_icons() -> str:
    import icons
    return "".join(f'.st-key-nav-{n}, .st-key-navon-{n} {{ --icon: {icons.mask(n)}; }}' for n in ("home", "upload_file", "view_list", "search", "timeline", "table_view", "hub", "graphic_eq", "face", "photo_camera", "forum", "smart_toy", "person_search", "description"))


# ---- the console look: flat panels, thin lines, square corners -----------------------------------------------------------------
CSS_CONSOLE = r"""
.stApp { background: var(--paper); }
.stApp, .stMarkdown, .stMarkdown p, [data-testid="stWidgetLabel"] p { color: var(--ink-800); }
[data-testid="stMainBlockContainer"] [data-testid="stWidgetLabel"] p { color: var(--ink-500); font-size: 13px; }
[data-testid="stMainBlockContainer"] [data-testid="stMarkdownContainer"] { margin-bottom: 0 !important; }          /* Streamlit pulls the next element up by 1rem */

[data-testid="stSidebar"] { background: var(--navy-900); border-right: 1px solid var(--line); }
[data-testid="stSidebar"][aria-expanded="true"] { min-width: 236px; max-width: 236px; }
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: 2px !important; } [data-testid="stSidebar"] [data-testid="stPageLink"] { padding: 0; }
.sp-brand.big { gap: 12px; padding: 2px 18px 16px; margin-bottom: 12px; border-bottom: 1px solid var(--line); } .sp-brand.big svg { width: 34px; height: 38px; }
.sp-brand .name { font-size: 16px; letter-spacing: .1em; } .sp-brand .tag { font-size: 12px; }
.sp-navgroup { padding: 0 18px; margin: 16px 0 16px; font-size: 12px; letter-spacing: 0; text-transform: none; color: var(--ink-400); }
[data-testid="stSidebar"] label p, [data-testid="stSidebar"] [data-testid="stWidgetLabel"] p { font-size: 12px; letter-spacing: 0; text-transform: none; }
.sp-user { margin: 20px 14px 14px; padding: 12px 0 12px; border: 0; border-top: 1px solid var(--line); border-radius: 0; background: none; } .sp-user .av { border-radius: 3px; background: var(--navy-700); color: #fff !important; } .sp-sidefoot { margin: 16px; border: 0; padding: 0; }
.sp-dot { box-shadow: none; background: var(--ok); }
[data-testid="stSidebar"] .stButton, [data-testid="stSidebar"] [data-testid="stSelectbox"] { padding: 0 14px; }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] { border-radius: 0; padding: 7px 16px; border-left: 3px solid transparent; }
[class*="st-key-navon-"] [data-testid="stPageLink-NavLink"] { background: #18263D !important; border-left-color: var(--accent) !important; }
[class*="st-key-navon-"] [data-testid="stPageLink-NavLink"] p, [class*="st-key-navon-"] [data-testid="stPageLink-NavLink"] span { color: #fff !important; font-weight: 600; }

.sp-topbar { flex-wrap: nowrap; padding: 6px 0 12px; margin-bottom: 20px; } .sp-event { color: var(--ink-400); font-size: 12.5px; white-space: nowrap; flex: none; } .sp-event .ms { display: none; }
.sp-crumb { font-size: 13px; min-width: 0; white-space: nowrap; } .sp-crumb > span:not(.sep):not(.logo) { overflow: hidden; text-overflow: ellipsis; } .sp-crumb .logo { display: none; }
h1.sp-title { font-size: 26px !important; font-weight: 600 !important; letter-spacing: -.01em; }
.sp-subrow { display: flex; align-items: baseline; justify-content: space-between; gap: 14px; flex-wrap: wrap; margin: 4px 0 0; } .sp-subrow .sp-sub { margin: 0; font-size: 14px; max-width: 90ch; }
.sp-pill { background: none; border: 0; padding: 0; color: var(--ink-400); font-weight: 500; font-size: 12.5px; } .sp-pill .ms { display: none; }

.sp-section { margin: 14px 0 0; align-items: baseline; font-size: 16px; font-weight: 600; letter-spacing: 0; color: var(--ink-900); }
.sp-section small { color: var(--ink-500); font-size: 12.5px; }
.st-key-viewer .sp-section, [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > .stElementContainer:first-child .sp-section { margin-top: 0; }
.stElementContainer:has(.sp-section) + [data-testid="stLayoutWrapper"]:has(> [class*="st-key-spcard"]) { margin-top: -7px; }
[class*="st-key-spcard"] { background: var(--white) !important; border: 1px solid var(--line) !important; border-radius: var(--r-card) !important; padding-bottom: 16px !important; }
[class*="st-key-spcard"] [class*="st-key-spcard"] { background: var(--navy-950) !important; }

.sp-stats { border-radius: var(--r-card); } .sp-stat { padding: 14px 18px; } .sp-stat .top { font-size: 13px; } .sp-stat .top .ms { display: none; } .sp-stat .val { font-size: 28px; font-weight: 600; font-variant-numeric: tabular-nums; }
.sp-badge { border-radius: 3px; padding: 2px 8px; font-weight: 600; } .sp-badge i { border-radius: 1px; width: 6px; height: 6px; } .sp-chip { border-radius: 3px; } .sp-decided, .sp-sev { border-radius: 3px; letter-spacing: 0; text-transform: none; }
.sp-bar .track, .sp-bar .fill { border-radius: 0; } .sp-bar .track { height: 5px; } .sp-pillhash { border-radius: 3px; background: var(--navy-950); color: var(--ink-700); }
.sp-tl { border-left: 1px solid var(--ink-300); } .sp-tl .ev:before { left: -27px; width: 7px; height: 7px; border: 0; border-radius: 0; background: var(--ink-400); } .sp-tl .ev.review:before { background: var(--accent); } .sp-tl .ev.export:before { background: var(--ok); }
.sp-ent { border-radius: 3px; } .sp-thumb { border-radius: 2px; } .sp-find { border-left-width: 3px; }

.sp-status-bar { display: flex; gap: 28px; align-items: center; flex-wrap: wrap; padding: 0 18px 0 0; border-radius: var(--r-card); background: var(--white); border: 1px solid var(--line); overflow: hidden; min-height: 62px; }
.sp-status-bar .big { align-self: stretch; display: flex; align-items: center; padding: 0 22px; font-weight: 700; font-size: 18px; border-right: 1px solid; } .sp-status-bar .big .ms { display: none; }
.sp-status-bar .ok { color: var(--ok); background: var(--ok-bg); border-color: var(--ok-line); } .sp-status-bar .warn { color: var(--warn); background: var(--warn-bg); border-color: var(--warn-line); }
.sp-status-bar .bad { color: #fff; background: #B3262F; border-color: #B3262F; } .sp-status-bar .none { color: var(--none); background: var(--none-bg); border-color: var(--none-line); }
.sp-status-bar small { display: block; color: var(--ink-500); font-size: 12px; } .sp-status-bar .n { font-weight: 600; font-size: 19px; color: var(--ink-900); white-space: nowrap; font-variant-numeric: tabular-nums; }
.sp-status-bar .file { margin-left: auto; color: var(--ink-600); font-size: 13.5px; word-break: break-all; }
.sp-cmp { font-size: 13px; font-weight: 500; color: var(--ink-600); }

.sp-bars { display: flex; align-items: flex-end; gap: 8px; height: 214px; padding: 8px 0 0; }
.sp-bars > div { flex: 1; min-width: 0; max-width: 80px; height: 100%; display: flex; flex-direction: column; justify-content: flex-end; text-align: center; font-size: 12px; color: var(--ink-500); }
.sp-bars i { display: block; background: currentColor; margin-top: 4px; } .sp-bars span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; margin-top: 6px; }
.sp-act, .sp-info { width: 100%; border-collapse: collapse; font-size: 13.5px; } .sp-act td, .sp-info td { padding: 9px 0 !important; border-width: 1px 0 0 !important; border-style: solid !important; border-color: var(--line) !important; vertical-align: top; } .sp-act td { vertical-align: middle; } .sp-act tr:first-child td, .sp-info tr:first-child td { border-top: 0 !important; }
.sp-info td:first-child { color: var(--ink-500); width: 36%; } .sp-info .hash { font: 12px var(--mono); word-break: break-all; }
.sp-act tr, .sp-info tr, .sp-act, .sp-info { border: 0 !important; } .sp-act tr:first-child td, .sp-info tr:first-child td { border-top-width: 0 !important; padding-top: 2px !important; }
[class*="st-key-cx_"] button { padding: .45rem .4rem !important; font-size: 13.5px !important; }
.sp-me { display: flex; justify-content: flex-end; margin: 6px 0 12px; } .sp-me span { background: #1D4ED8; color: #fff; padding: 10px 15px; border-radius: 12px 12px 3px 12px; max-width: 80%; font-size: 15px; }
.sp-bot { display: flex; gap: 12px; margin: 0 0 12px; } .sp-bot > .sp-ic { flex: none; } .sp-bot > div:last-child { background: #101C36; border: 1px solid #2A416D; border-radius: 3px 12px 12px 12px; padding: 12px 16px; word-break: break-word; line-height: 1.6; font-size: 15px; }
.sp-bot .li { display: flex; gap: 10px; margin: 5px 0; } .sp-bot .li i { flex: none; min-width: 14px; font-style: normal; color: #7DB7FF; font-weight: 600; } .sp-bot .ln:first-child { font-weight: 600; } .sp-bot b { color: #fff; } .sp-bot b.am { color: #FFB4B4; }
.sp-q { margin: 2px 0 8px; font-weight: 600; } .sp-a { padding: 0 0 0 14px; border-left: 2px solid var(--accent); white-space: pre-line; word-break: break-word; line-height: 1.6; font-size: 14px; }

/* home: the four main tools show what a result looks like */
[class*="st-key-feat"] { height: 100%; background: var(--white); border: 1px solid var(--line); border-radius: var(--r-card); padding: 20px !important; } [class*="st-key-feat"]:hover { border-color: var(--ink-400); }
.sp-big { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.05fr); gap: 26px; min-height: 182px; } .sp-big b.nm { display: block; color: var(--ink-900); font-size: 20px; font-weight: 600; line-height: 1.25; } .sp-big p { color: var(--ink-600); font-size: 14px; line-height: 1.5; margin: 8px 0 0 !important; }
.sp-out { background: var(--navy-950); border: 1px solid var(--line); border-radius: 3px; padding: 10px 14px 12px; font-size: 13px; color: var(--ink-700); align-self: start; } .sp-out .cap { color: var(--ink-400); font-size: 12px; padding-bottom: 6px; }
.sp-out .r { display: flex; justify-content: space-between; gap: 10px; padding: 6px 0; border-top: 1px solid var(--line); } .sp-out .r > * { flex: 1; } .sp-out .r > :last-child { text-align: right; } .sp-out .bad { color: var(--bad); font-weight: 600; } .sp-out .ok { color: var(--ok); } .sp-out svg { display: block; width: 100%; height: 58px; margin: 2px 0 6px; }
.sp-small b { color: var(--ink-900); font-size: 14.5px; font-weight: 600; display: block; } .sp-small span { display: block; color: var(--ink-500); font-size: 13px; line-height: 1.45; margin-top: 3px; min-height: 38px; }

.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] > button { transition: background .1s, border-color .1s; }
[data-testid="stBaseButton-secondary"], [data-testid="stSidebar"] [data-testid="stBaseButton-secondary"], [data-testid="stBaseButton-secondaryFormSubmit"] { background: transparent; color: var(--ink-800); border: 1px solid var(--ink-300) !important; box-shadow: none; }
[data-testid="stBaseButton-secondary"]:hover, [data-testid="stBaseButton-secondaryFormSubmit"]:hover { background: var(--ink-100); color: #fff; border-color: var(--ink-400) !important; }
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] { background: var(--accent) !important; color: #fff !important; border: 1px solid var(--accent) !important; box-shadow: none; }
[data-testid="stBaseButton-primary"]:hover, [data-testid="stBaseButton-primaryFormSubmit"]:hover { background: #245AC8 !important; }
[class*="st-key-cx_y"] button { background: #B3262F !important; color: #fff !important; border-color: #B3262F !important; } [class*="st-key-cx_y"] button:hover { background: #97202A !important; }
[data-testid="stBaseButton-pills"], [data-testid="stBaseButton-pillsActive"] { border-radius: 3px; } [data-testid="stBaseButton-pillsActive"], [data-testid="stBaseButton-segmented_controlActive"] { background: #1B3157 !important; border-color: var(--accent) !important; color: #fff !important; }
[data-testid="stFileUploader"] section, [data-testid="stFileUploaderDropzone"] { background: var(--navy-950) !important; border: 1px dashed var(--ink-300); } [data-testid="stFileUploader"] section:hover { border-color: var(--accent-600); }
[data-testid="stExpander"] { background: var(--white); } .sp-empty { background: var(--white); border: 1px solid var(--line); } .sp-empty .ic { border-radius: 4px; } [data-testid="stImage"] img { border-radius: 2px; border-color: var(--line); }
.sp-hero { background: var(--white); border: 1px solid var(--line); } .sp-hero:after { display: none; } .sp-hero .chips span { border-radius: 3px; }
@media (max-width: 1100px) { .sp-event { display: none; } .sp-big { grid-template-columns: 1fr; } }
"""


CSS_GLOW = r"""
[class*="st-key-df_up"] [data-testid="stFileUploaderDropzone"], [class*="st-key-ai_up"] [data-testid="stFileUploaderDropzone"] { min-height: 96px; padding: 16px; }
.stApp { background: radial-gradient(1000px 560px at 85% -12%, rgba(59,124,255,.20), transparent 62%), radial-gradient(800px 520px at 8% 108%, rgba(116,199,255,.08), transparent 60%), var(--paper); background-attachment: fixed; }
[data-testid="stSidebar"] { background: linear-gradient(180deg, #0C1833, #070E1E); } .sp-brand.big svg { filter: drop-shadow(0 0 9px rgba(59,124,255,.85)); }
.ph { width: 1.25em; height: 1.25em; vertical-align: -.25em; flex: none; }

/* menu: our icons instead of Streamlit's */
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] [data-testid="stIconMaterial"] { font-size: 0 !important; width: 21px; height: 21px; display: block; background: #7F96BD; -webkit-mask: var(--icon) center/contain no-repeat; mask: var(--icon) center/contain no-repeat; }
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover [data-testid="stIconMaterial"] { background: #C5D8F8; } [class*="st-key-navon-"] [data-testid="stIconMaterial"] { background: var(--accent-600) !important; filter: drop-shadow(0 0 5px rgba(116,199,255,.7)); }
[class*="st-key-navon-"] [data-testid="stPageLink-NavLink"] { background: linear-gradient(90deg, rgba(59,124,255,.34), rgba(59,124,255,.05)) !important; border-left-color: var(--accent-600) !important; }

[class*="st-key-spcard"], .sp-stats, .sp-status-bar, [class*="st-key-feat"] { box-shadow: 0 0 0 1px rgba(59,124,255,.05), 0 6px 26px rgba(20,60,150,.18); } [class*="st-key-spcard"] [class*="st-key-spcard"] { box-shadow: none; }
.sp-stat .top .ph { color: var(--accent-600); width: 22px; height: 22px; } .sp-stat.bad .top .ph { color: var(--bad); } .sp-stat.warn .top .ph { color: var(--warn); } .sp-stat.ok .top .ph { color: var(--ok); }
.sp-stat .val { text-shadow: 0 0 20px rgba(59,124,255,.75); } .sp-status-bar .big { gap: 9px; } .sp-status-bar .bad { background: linear-gradient(135deg, #D02F3D, #9E1D2C); box-shadow: 0 0 26px rgba(224,60,74,.5); }
.sp-empty .ic { width: 58px; height: 58px; } .sp-empty .ic .ph { width: 32px; height: 32px; } .sp-pill .ph, .sp-event .ph { display: none; }

[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] { background: linear-gradient(180deg, #4685FF, #2560DB) !important; border-color: #5B93FF !important; box-shadow: 0 0 18px rgba(59,124,255,.45) !important; }
[data-testid="stBaseButton-primary"]:hover, [data-testid="stBaseButton-primaryFormSubmit"]:hover { background: linear-gradient(180deg, #5C94FF, #2E6BEA) !important; box-shadow: 0 0 28px rgba(59,124,255,.75) !important; }
[class*="st-key-cx_y"] button { background: linear-gradient(180deg, #D8394A, #A8202F) !important; border-color: #E4606D !important; box-shadow: 0 0 16px rgba(224,60,74,.35) !important; }

.st-key-feat0, .st-key-feat1, .st-key-feat2, .st-key-feat3 { padding: 24px !important; border-color: rgba(91,147,255,.42) !important; background: radial-gradient(420px 260px at 0 0, rgba(59,124,255,.26), transparent 70%), #0F1B36 !important; transition: border-color .15s, box-shadow .15s; }
.st-key-feat0:hover, .st-key-feat1:hover, .st-key-feat2:hover, .st-key-feat3:hover { border-color: var(--accent-600) !important; box-shadow: 0 0 34px rgba(59,124,255,.42); }
.sp-ic { display: grid; place-items: center; width: 56px; height: 56px; margin-bottom: 16px; border-radius: 12px; color: #fff; background: linear-gradient(160deg, #3F80FF, #1E49AE); box-shadow: 0 0 24px rgba(59,124,255,.55), inset 0 1px 0 rgba(255,255,255,.28); } .sp-ic .ph { width: 32px; height: 32px; }
.sp-ic.s { width: 38px; height: 38px; margin-bottom: 12px; border-radius: 9px; color: var(--accent-600); background: #14284D; box-shadow: inset 0 0 0 1px rgba(116,199,255,.32); } .sp-ic.s .ph { width: 22px; height: 22px; }
.sp-out { background: rgba(5,10,22,.72); border-color: #26406E; border-radius: 6px; } .sp-bars i { box-shadow: 0 0 12px -2px currentColor; }
"""


def css() -> str:
    return "<style>" + _root() + CSS_STATIC + CSS_CONSOLE + CSS_GLOW + _menu_icons() + "</style>"


def inject() -> None:
    """Inject the global CSS. Cheap and idempotent per run (Streamlit re-renders it each rerun; there is no flicker)."""
    st.session_state["_cards"] = 0
    st.markdown(css(), unsafe_allow_html=True)
