"""Satyapath design system: tokens (colours, type scale, spacing, radius, shadows) and the global CSS.

One place for every visual decision. Pages never hard-code colours or sizes: they use `components` or the CSS classes
defined here (`sp-*`). The look follows Auditra: Inter on a pale "paper" background, a navy sidebar with grouped navigation,
white cards with 1px borders and 12px radius, small-caps badges, dot statuses. Satyapath's accent is saffron.
"""
from __future__ import annotations

from pathlib import Path

import streamlit as st

VERSION = "0.1"

# ---- palette -----------------------------------------------------------------------------------------------------------
NAVY_950, NAVY_900, NAVY_800, NAVY_700 = "#08152A", "#0B1F3A", "#12294A", "#1D3A63"
ACCENT, ACCENT_600, ACCENT_100, ACCENT_50 = "#F28C28", "#D9730D", "#FFE2BF", "#FFF4E6"
PAPER, WHITE, LINE = "#F6F8FB", "#FFFFFF", "#E4E7EC"
INK = {50: "#F9FAFB", 100: "#F2F5F8", 200: "#E4E7EC", 300: "#D0D5DD", 400: "#98A2B3", 500: "#667085", 600: "#475467",
       700: "#344054", 800: "#1D2939", 900: "#172033"}
# semantic verdict colours: (solid, tint background, tint border)
VERDICT = {
    "Consistent": ("#1E8E5A", "#E7F6EE", "#BFE6D0"),
    "Needs review": ("#B26A00", "#FFF4DB", "#F3D9A0"),
    "Strong signs of tampering": ("#C62828", "#FDECEC", "#F5C2C2"),
    "Not analysed": ("#667085", "#F2F5F8", "#E4E7EC"),
}
SEVERITY = {  # finding severity from its 0-1 score: (label, solid, tint)
    "high": ("High", "#C62828", "#FDECEC"), "medium": ("Medium", "#B26A00", "#FFF4DB"),
    "low": ("Low", "#1B6FB3", "#E8F2FB"), "info": ("Info", "#667085", "#F2F5F8"),
}

# ---- scales ---------------------------------------------------------------------------------------------------------------
SPACE = {1: 4, 2: 8, 3: 16, 4: 24, 5: 32}
RADIUS_CARD, RADIUS_CONTROL = 12, 8
FONT = '"Inter", "Segoe UI Variable Text", "Segoe UI", system-ui, -apple-system, Roboto, sans-serif'
MONO = 'ui-monospace, "Cascadia Code", "SF Mono", Consolas, monospace'
TYPE = {"title": (32, 700), "section": (18, 650), "body": (14, 400), "caption": (12, 500)}

_STATIC_FONT = Path(__file__).parent / "static" / "fonts" / "Inter.woff2"


def _root() -> str:
    v = {f"--navy-{k}": c for k, c in (("950", NAVY_950), ("900", NAVY_900), ("800", NAVY_800), ("700", NAVY_700))}
    v.update({"--accent": ACCENT, "--accent-600": ACCENT_600, "--accent-100": ACCENT_100, "--accent-50": ACCENT_50,
              "--paper": PAPER, "--white": WHITE, "--line": LINE, "--font": FONT, "--mono": MONO,
              "--r-card": f"{RADIUS_CARD}px", "--r-ctl": f"{RADIUS_CONTROL}px",
              "--shadow-sm": "0 1px 2px rgba(16,24,40,.06)", "--shadow-md": "0 6px 16px rgba(16,24,40,.10)"})
    v.update({f"--ink-{k}": c for k, c in INK.items()})
    v.update({f"--sp-{k}": f"{px}px" for k, px in SPACE.items()})
    for name, (px, w) in TYPE.items():
        v[f"--fs-{name}"], v[f"--fw-{name}"] = f"{px}px", str(w)
    for name, (solid, tint, border) in VERDICT.items():
        key = {"Consistent": "ok", "Needs review": "warn", "Strong signs of tampering": "bad", "Not analysed": "none"}[name]
        v[f"--{key}"], v[f"--{key}-bg"], v[f"--{key}-line"] = solid, tint, border
    face = ""
    if _STATIC_FONT.is_file():   # optional offline Inter: drop Inter.woff2 into app/static/fonts/
        face = "@font-face{font-family:'Inter';src:url('app/static/fonts/Inter.woff2') format('woff2');font-weight:100 900;font-display:swap}"
    return face + ":root{" + ";".join(f"{k}:{val}" for k, val in v.items()) + "}"


CSS_STATIC = r"""
html, body, .stApp, [data-testid="stAppViewContainer"], button, input, textarea, select { font-family: var(--font) !important; }
.stApp { background: var(--paper); color: var(--ink-900); font-size: var(--fs-body); }
code, pre, .sp-mono { font-family: var(--mono) !important; }
.ms { font-family: "Material Symbols Rounded"; font-weight: 400; font-style: normal; line-height: 1; letter-spacing: normal;
      text-transform: none; display: inline-block; white-space: nowrap; font-feature-settings: "liga"; -webkit-font-smoothing: antialiased;
      font-size: 18px; vertical-align: -4px; }

/* ---- chrome: hide Streamlit's own menu/footer, tighten padding ---- */
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"], .stDeployButton { display: none !important; visibility: hidden; }
header[data-testid="stHeader"] { background: transparent; height: 2.5rem; }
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
@media (max-width: 1400px) { [data-testid="stMainBlockContainer"], .block-container { padding: 0.6rem 1.5rem 2.5rem 1.5rem !important; } .sp-title { font-size: 28px; } }
@media (prefers-reduced-motion: reduce) { * { animation-duration: .01ms !important; transition-duration: .01ms !important; } }
"""


def css() -> str:
    return "<style>" + _root() + CSS_STATIC + "</style>"


def inject() -> None:
    """Inject the global CSS. Cheap and idempotent per run (Streamlit re-renders it each rerun; there is no flicker)."""
    st.markdown(css(), unsafe_allow_html=True)
