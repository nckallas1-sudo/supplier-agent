"""אפליקציית Streamlit לסוכן הערכת הספקים.

הרצה מקומית:  streamlit run app.py

שלוש לשוניות (האפליקציה נפתחת על הראשונה):
  1. שאלו את הסוכן   - שדה שאלה, כפתורי דוגמה, צעדי הסוכן, אישור לפני יצירת טיוטה.
  2. אשף בחירת ספק   - 4 צעדים: פרטי ההזמנה, משקלים, פודיום + גרף וילסון + טבלה, טיוטה באישור.
                        הדירוג מחושב ישירות בכלי rank_suppliers, בלי מודל, ולכן מתעדכן מיד.
  3. טיוטות הזמנה    - מה שנכתב לקובץ אחרי לחיצה על "אשר".

העיצוב: צבעי הרכיבים של Streamlit ב-.streamlit/config.toml, ושאר העיצוב (כרטיסים, RTL) ב-ui/style.css.
"""
import html
import json
import os
import re
from datetime import timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

st.set_page_config(page_title="סוכן הערכת ספקים", page_icon="📦", layout="wide")

# מפתחות: מקומית מגיעים מ-.env (agent.py טוען אותו). בענן מגיעים מ-Secrets של Streamlit.
try:
    for _k, _v in st.secrets.items():
        if isinstance(_v, str):
            os.environ.setdefault(_k, _v)
except Exception:  # אין קובץ secrets מקומי - זה תקין
    pass

import agent  # noqa: E402  (אחרי טעינת המפתחות)
import tools  # noqa: E402

# ------------------------------------------------------------------ עיצוב
st.markdown("<style>" + (Path(__file__).parent / "ui" / "style.css").read_text(encoding="utf-8") + "</style>",
            unsafe_allow_html=True)
# מחוונים: Streamlit ממקם את העיגול לפי שפת הדפדפן (בעברית 0 מימין), אבל את הפס הצבוע תמיד משמאל,
# ואת התוויות 0/1 לפי כיוון העמוד. בלי התיקון, בדפדפן בעברית 0.40 נראה כמו 0.60.
SLIDER_RTL = (st.context.locale or "").split("-")[0].lower() in {"he", "iw", "ar", "fa", "ur", "yi"}
if SLIDER_RTL:
    slider_css = '.stSlider [role="group"] > div > div:first-child { scale: -1 1; }'  # הפס מימין לשמאל
else:
    slider_css = '.stSlider [role="group"] { direction: ltr; }'  # הכול משמאל לימין
st.markdown(f"<style>{slider_css}</style>", unsafe_allow_html=True)
ACCENT = st.get_option("theme.primaryColor") or "#2f7a5b"  # צבע הגרף לפי ערכת הצבעים

CRITERIA_HE = {"price": "מחיר", "on_time": "עמידה בזמנים", "quality": "איכות", "lead_time": "זמן אספקה"}
CRITERIA_ICON = {"price": "💰", "on_time": "⏱️", "quality": "✅", "lead_time": "🚚"}
DEFAULT_W = {"price": 0.4, "on_time": 0.3, "quality": 0.2, "lead_time": 0.1}
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}
EXAMPLES = [
    ("🏆", "המלצה", "איזה ספק לבחור ל-500 יחידות של P-200 עד 1.1.2027?"),
    ("⏱️", "עמידה בזמנים", "מה אחוז האספקות בזמן של Alpha Components?"),
    ("⚖️", "השוואה", "השווה בין Alpha ל-Beta על 500 יחידות של P-200 עד 15.1.2027"),
    ("🛡️", "אמינות", "איזה ספק הכי אמין בזמנים ל-500 יחידות של P-200 עד 1.1.2027?"),
    ("❓", "מחוץ לתחום", "האם Beta Industries עומדת לפשוט רגל?"),
]
ERROR_MESSAGES = {
    "rate_limit": "הגענו למגבלת הקצב של ספק המודל (שגיאה 429). חכו דקה ונסו שוב, או בחרו מודל אחר בסרגל הצד.",
    "max_steps": "הסוכן לא הגיע לתשובה סופית במספר הצעדים המותר. נסו לנסח את השאלה בצורה ממוקדת יותר.",
    "missing_key": "חסר מפתח API למודל שנבחר. הוסיפו אותו לקובץ ‎.env (מקומית) או ל-Secrets (בענן).",
    "rate_limit_daily": "נגמרה המכסה היומית החינמית של המודל הזה (שגיאה 429). היא מתאפסת בכל יום ב-10:00 בבוקר שעון ישראל. בינתיים בחרו מודל אחר בסרגל הצד.",
    "overloaded": "השרתים של ספק המודל עמוסים כרגע (שגיאה 503). זו תקלה זמנית אצל הספק. נסו שוב בעוד כמה דקות, או בחרו מודל אחר בסרגל הצד.",
    "timeout": "ספק המודל לא ענה בזמן. נסו שוב, או בחרו מודל אחר בסרגל הצד.",
    "api_error": "ספק המודל החזיר שגיאה. נסו שוב בעוד רגע, או בחרו מודל אחר בסרגל הצד.",
    "unknown": "משהו השתבש בזמן הריצה. נסו שוב.",
}


def friendly_error(err: str) -> str:
    if err.startswith("rate_limit_daily"):
        return ERROR_MESSAGES["rate_limit_daily"]
    if err.startswith("rate_limit"):
        return ERROR_MESSAGES["rate_limit"]
    if err.startswith("max_steps"):
        return ERROR_MESSAGES["max_steps"]
    if err.startswith("api_error") and ("Timeout" in err or "timed out" in err):
        return ERROR_MESSAGES["timeout"]
    if err.startswith("api_error") and ("503" in err or "UNAVAILABLE" in err):
        return ERROR_MESSAGES["overloaded"]
    if err.startswith("api_error"):
        return ERROR_MESSAGES["api_error"]
    if err.startswith("Missing environment variable"):
        return ERROR_MESSAGES["missing_key"]
    return ERROR_MESSAGES["unknown"]


def html_block(markup: str):
    """HTML בשורה אחת: שורות מוזחות בתוך markdown מוצגות כבלוק קוד."""
    st.markdown(re.sub(r"\n\s*", "", markup), unsafe_allow_html=True)


# ------------------------------------------------------------------ מצב
ss = st.session_state
ss.setdefault("messages", [])       # [{"role", "content", "steps"?, "error"?}]
ss.setdefault("pending", None)      # פעולה של הסוכן שממתינה לאישור
ss.setdefault("queued", None)       # שאלה מכפתור דוגמה
ss.setdefault("retry_from", None)   # המודל שנכשל, כשהשאלה נשלחת שוב למודל אחר
ss.setdefault("model_key", agent.CONFIG["default"])
ss.setdefault("wiz_pending", None)  # טיוטה מהאשף שממתינה לאישור
ss.setdefault("wiz_result", None)   # תוצאת יצירת הטיוטה מהאשף


for _c, _w in DEFAULT_W.items():
    ss.setdefault(f"w_{_c}", _w)    # ערכי המחוונים באשף


def reset_weights():
    for c, w in DEFAULT_W.items():
        ss[f"w_{c}"] = w


def reset_chat():
    ss.messages, ss.pending, ss.queued, ss.retry_from = [], None, None, None


def retry_with(model: str):
    """שולח שוב את השאלה האחרונה למודל אחר. השאלה והשגיאה יוצאות מהשיחה, כדי שהשאלה לא תופיע פעמיים."""
    failed = ss.messages.pop()
    ss.queued = ss.messages.pop()["content"]
    ss.retry_from = failed["model"]
    ss.model_key = model  # גם בחירת המודל בסרגל הצד מתעדכנת


# ------------------------------------------------------------------ תצוגת תוצאות כלים
def _fmt(x, digits=None) -> str:
    """מחרוזת לתצוגה: תא ריק במקום None, מספר שלם בלי נקודה עשרונית."""
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    if digits is None:
        return f"{int(x):,}" if float(x).is_integer() else f"{x:,}"
    return f"{x:,.{digits}f}"


REASON_HE = [  # הכלים מחזירים סיבות באנגלית (למודל). בממשק מציגים אותן בעברית.
    (r"quote expired on (\S+)", r"ההצעה פגה ב-\1"),
    (r"MOQ (\d+) is larger than qty (\d+)", r"כמות מינימום \1 גדולה מהכמות \2"),
    (r"earliest arrival (\S+) is after need_by (\S+)", r"יגיע לכל המוקדם ב-\1, אחרי התאריך הנדרש \2"),
]


def reason_he(text: str) -> str:
    for pat, rep in REASON_HE:
        text = re.sub(pat, rep, text)
    text = re.sub(r"(\d{4})-(\d\d)-(\d\d)", r"\3.\2.\1", text)  # תאריך כמו בשאר הממשק
    return re.sub(r"(?<![\d.])\d{4,}(?![\d.])", lambda m: f"{int(m.group()):,}", text)


def ranking_table(result: dict) -> pd.DataFrame:
    """כל התאים הם מחרוזות: כך לא מופיע None ולא 40.000 במקום 40."""
    rows = []
    for r in result.get("ranking", []):
        lo, hi = r["on_time_wilson95"]
        rows.append({
            "דירוג": _fmt(r["rank"]), "ספק": f"{r['supplier_id']} {r['name']}",
            "מחיר ליחידה": _fmt(r["unit_price"], 2), "סה\"כ": _fmt(r["total_price"], 0),
            "זמן אספקה (ימים)": _fmt(r["lead_time_days"]), "אספקות": _fmt(r["deliveries"]),
            "בזמן": f"{r['on_time_rate']:.0%}", "רווח וילסון 95%": f"{lo:.0%}–{hi:.0%}",
            "PPM": _fmt(r["defect_ppm"]),
            **{f"ציון {CRITERIA_HE[c]}": _fmt(r["scores"][c], 3) for c in tools.CRITERIA},
            "ציון כולל": _fmt(r["total_score"], 3),
            "הערה": "⚠️ מעט נתונים" if r["low_data_warning"] else "",
        })
    for r in result.get("rejected", []):
        rows.append({"דירוג": "", "ספק": f"{r['supplier_id']} {r['name']}",
                     "מחיר ליחידה": _fmt(r.get("unit_price"), 2), "סה\"כ": _fmt(r.get("total_price"), 0),
                     "זמן אספקה (ימים)": _fmt(r.get("lead_time_days")),
                     "הערה": "נפסל: " + "; ".join(reason_he(x) for x in r["reasons"])})
    return pd.DataFrame(rows).fillna("")


def style_rejected(df: pd.DataFrame):
    def color(row):
        gray = row.get("הערה", "").startswith("נפסל")
        return ["color: #9e9e9e; background-color: rgba(128,128,128,.08)" if gray else ""] * len(row)
    return df.style.apply(color, axis=1)


def ontime_chart(result: dict):
    data = [{"ספק": r["name"], "בזמן": r["on_time_rate"],
             "lo": r["on_time_wilson95"][0], "hi": r["on_time_wilson95"][1],
             "אספקות": r["deliveries"]} for r in result.get("ranking", [])]
    if not data:
        return None
    df = pd.DataFrame(data)
    base = alt.Chart(df).encode(y=alt.Y("ספק:N", sort="-x", title=None))
    bars = base.mark_bar(color=ACCENT, opacity=0.3, cornerRadiusEnd=4).encode(
        x=alt.X("בזמן:Q", scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%"), title=None),
        tooltip=["ספק", alt.Tooltip("בזמן:Q", format=".0%"), "אספקות",
                 alt.Tooltip("lo:Q", format=".0%", title="וילסון מ-"),
                 alt.Tooltip("hi:Q", format=".0%", title="וילסון עד")])
    err = base.mark_rule(color=ACCENT, strokeWidth=3).encode(x="lo:Q", x2="hi:Q")
    dot = base.mark_point(color=ACCENT, filled=True, size=55).encode(x="בזמן:Q")
    return (bars + err + dot).properties(height=30 * len(df) + 30)


def supplier_card(r: dict) -> str:
    """כרטיס ספק: מחיר, אספקה, PPM, ופס עמידה בזמנים (מימין לשמאל) עם רווח וילסון."""
    lo, hi = r["on_time_wilson95"]
    rate = r["on_time_rate"]
    warn = '<span class="sc-warn">⚠️ מעט נתונים, ההערכה לא אמינה</span>' if r["low_data_warning"] else ""
    return f"""
      <div class="sc{' sc-top' if r['rank'] == 1 else ''}">
        <div class="sc-head"><span class="sc-medal">{MEDALS.get(r['rank'], f"#{r['rank']}")}</span>
          <div><b>{html.escape(r['name'])}</b><small>{r['supplier_id']}</small></div>
          <span class="sc-score" title="ציון כולל">{r['total_score']:.3f}</span></div>
        <div class="sc-stats">
          <div><small>ליחידה</small><b>{r['unit_price']:.2f}</b></div>
          <div><small>אספקה</small><b>{r['lead_time_days']} ימים</b></div>
          <div><small>PPM</small><b>{_fmt(r['defect_ppm'])}</b></div></div>
        <div class="sc-ot"><small>בזמן {rate:.0%} · וילסון <bdi dir="ltr">{lo:.0%}–{hi:.0%}</bdi> · {r['deliveries']} אספקות</small>
          <div class="sc-bar"><div class="sc-fill" style="width:{rate:.0%}"></div>
          <div class="sc-range" style="right:{lo:.0%};width:{hi - lo:.0%}"></div></div></div>
        {warn}
      </div>"""


def rejected_card(r: dict) -> str:
    reasons = "; ".join(reason_he(x) for x in r["reasons"])
    return f"""<div class="sc sc-rej"><div class="sc-head"><span class="sc-medal">⛔</span>
      <div><b>{html.escape(r['name'])}</b><small>{r['supplier_id']}</small></div></div>
      <small>{html.escape(reasons)}</small></div>"""


def _qty(x) -> str:
    return f"{x:,}" if isinstance(x, int) else str(x)


def approval_box(key: str, a: dict) -> tuple[bool, bool]:
    """מסגרת אישור לפני פעולת כתיבה. מחזירה (אושר, בוטל)."""
    with st.container(border=True, key=key):
        st.markdown("#### ✋ נדרש אישור לפני יצירת טיוטת הזמנה")
        st.markdown(f"ספק: **{a.get('supplier_id')}** · פריט: **{a.get('item')}** · "
                    f"כמות: **{_qty(a.get('qty'))}**  \nנימוק: {agent.format_answer(str(a.get('reason', '')))}")
        b1, b2 = st.columns(2)
        ok = b1.button("✅ אשר", type="primary", width="stretch", key=f"{key}_ok")
        no = b2.button("❌ בטל", width="stretch", key=f"{key}_no")
    return ok, no


def show_step_results(steps: list):
    """כרטיסים/טבלה לתוצאות שהן רשימה או מספרים, ואזור נפתח עם כל צעדי הסוכן."""
    for s in steps:
        res = s["result"]
        if s["tool"] == "rank_suppliers" and isinstance(res, dict) and res.get("ranking") is not None:
            if res["ranking"]:
                html_block('<div class="sc-grid">' + "".join(supplier_card(r) for r in res["ranking"][:3]) + "</div>")
            n_all = len(res["ranking"]) + len(res.get("rejected", []))
            with st.expander(f"📋 כל {n_all} הספקים בטבלה"):
                st.dataframe(style_rejected(ranking_table(res)), hide_index=True, width="stretch")
        elif s["tool"] == "get_supplier_kpis" and isinstance(res, dict) and "error" not in res:
            lo, hi = res["on_time_wilson95"]
            c1, c2, c3, c4 = st.columns([1.8, .8, 1.2, 1])
            c1.metric("ספק", res["name"])
            c2.metric("בזמן", f"{res['on_time']}/{res['deliveries']}")
            # \u202a...\u202c: טווח משמאל לימין, אחרת בעמוד RTL הוא מוצג הפוך ("99%–84%")
            c3.metric("רווח וילסון 95%", f"\u202a{lo:.0%}–{hi:.0%}\u202c")
            c4.metric("PPM פגומים", _fmt(res["defect_ppm"]) or "-")
    if steps:
        with st.expander(f"🔍 צעדי הסוכן ({len(steps)} קריאות לכלים)"):
            for i, s in enumerate(steps, 1):
                st.markdown(f"**{i}. `{s['tool']}`**")
                try:
                    args = json.loads(s["args"]) if isinstance(s["args"], str) else s["args"]
                except json.JSONDecodeError:
                    args = s["args"]
                st.caption("ארגומנטים")
                st.json(args, expanded=True)
                st.caption("תוצאה")
                st.json(s["result"], expanded=False)


# ------------------------------------------------------------------ סרגל צד
with st.sidebar:
    html_block("""
        <div class="side-brand"><span class="side-logo">📦</span>
        <div><b>סוכן הערכת ספקים</b><br><small>פרויקט גמר · מודלי שפה וסוכנים</small></div></div>
    """)
    model_key = st.selectbox(
        "🤖 מודל שפה", list(agent.CONFIG["models"]), key="model_key",
        help="החלפת מודל היא שינוי בהגדרה בלבד (models.json), בלי שינוי בקוד.",
    )
    st.button("🔄 שיחה חדשה", on_click=reset_chat, width="stretch")
    st.divider()
    st.caption(f"תאריך הנתונים: {tools.TODAY:%d.%m.%Y}. הנתונים סינתטיים.")
    st.caption("האפליקציה רצה בשכבה חינמית ו\"נרדמת\" כשאין שימוש. הטעינה הראשונה יכולה לקחת עשרות שניות.")

# ------------------------------------------------------------------ פס עליון
html_block(f"""
    <div class="topbar"><span class="tb-logo">📦</span>
      <div><b>סוכן הערכת ספקים</b>
      <small>שואלים בשפה חופשית, מקבלים המלצה מוסברת. שום הזמנה לא נוצרת בלי אישור שלכם.</small></div>
      <div class="chips"><span>🤖 {html.escape(model_key)}</span>
      <span>📅 נתונים נכון ל-{tools.TODAY:%d.%m.%Y}</span></div>
    </div>
""")

# הלשונית הראשונה ברשימה היא זו שנפתחת
tab_chat, tab_wiz, tab_drafts = st.tabs(["💬 שאלו את הסוכן", "🧭 אשף בחירת ספק", "📝 טיוטות הזמנה"])

# ------------------------------------------------------------------ לשונית 2: אשף
# נכתבת לפני השיחה בקוד, כי המשקלים שנבחרים כאן נשלחים גם לסוכן.
with tab_wiz:
    stepper = st.empty()

    with st.container(border=True, key="step1"):
        html_block('<div class="step-h"><span>1</span><b>מה צריך להזמין?</b></div>')
        items = sorted({q["item"] for q in tools._read("quotes.csv")})
        c1, c2, c3 = st.columns(3)
        item = c1.selectbox("פריט", items, index=items.index("P-200") if "P-200" in items else 0)
        qty = c2.number_input("כמות", min_value=1, value=500, step=50)
        need_by = c3.date_input("תאריך נדרש", value=tools.TODAY + timedelta(days=31),
                                min_value=tools.TODAY + timedelta(days=1), format="DD/MM/YYYY")

    with st.container(border=True, key="step2"):
        html_block('<div class="step-h"><span>2</span><b>מה הכי חשוב לכם?</b>'
                   '<small>הזיזו את המחוונים. האחוזים תמיד מסתכמים ל-100%, והדירוג מתעדכן מיד.</small></div>')
        raw_w = {c: ss[f"w_{c}"] for c in DEFAULT_W}
        pct = tools.percent_split(raw_w)  # לתצוגה בלבד: אחוזים שלמים שמסתכמים בדיוק ל-100
        # הכיתובים בקצות המחוון לפי הכיוון שלו, שתלוי בשפת הדפדפן
        ends = "rtl" if SLIDER_RTL else "ltr"
        for col, c in zip(st.columns(4), DEFAULT_W):
            with col, st.container(border=True, key=f"wc_{c}"):
                html_block(f'<div class="wcard"><div class="wi">{CRITERIA_ICON[c]}</div><b>{CRITERIA_HE[c]}</b>'
                           f'<div class="wpct">{pct[c]}%</div></div>')
                st.slider(CRITERIA_HE[c], 0.0, 1.0, step=0.05, key=f"w_{c}", label_visibility="collapsed")
                html_block(f'<div class="wends" style="direction:{ends}"><span>פחות חשוב</span><span>יותר חשוב</span></div>')
        total_w = sum(raw_w.values())
        weights = {c: round(v / total_w, 3) for c, v in raw_w.items()} if total_w else None
        c_sum, c_reset = st.columns([3.4, 1], vertical_alignment="center")
        with c_sum:
            if weights is None:
                st.error("לפחות משקל אחד חייב להיות גדול מ-0.")
            else:
                segs = "".join(f'<div class="ws-{c}" style="width:{p}%" title="{CRITERIA_HE[c]} {p}%">'
                               f'{CRITERIA_ICON[c] if p >= 5 else ""}</div>' for c, p in pct.items() if p)
                html_block(f'<div class="wsum"><b>סכום המשקלים: {sum(pct.values())}% ✓</b>'
                           f'<div class="wbar">{segs}</div></div>')
        c_reset.button("↺ חזרה לברירת המחדל", on_click=reset_weights, width="stretch", key="w_reset")

    result = tools.rank_suppliers(item, int(qty), need_by.isoformat(), weights) if weights else None
    ranking = result.get("ranking", []) if result and "error" not in result else []

    with st.container(border=True, key="step3"):
        if result is None:
            html_block('<div class="step-h"><span>3</span><b>ההמלצה</b></div>')
            st.info("הגדירו לפחות משקל אחד בצעד 2.")
        elif "error" in result:
            html_block('<div class="step-h"><span>3</span><b>ההמלצה</b></div>')
            st.error(result["error"])
        else:
            n_rej = len(result.get("rejected", []))
            html_block(f'<div class="step-h"><span>3</span><b>ההמלצה</b>'
                       f'<small>{len(ranking)} ספקים עומדים בדרישות, {n_rej} נפסלו</small></div>')
            if not ranking:
                st.warning("אין אף ספק שעומד בכל דרישות החובה.")
            elif len(ranking) >= 3:  # פודיום: מקום 2, מקום 1, מקום 3
                cells = "".join(
                    f'<div class="{"p1" if r["rank"] == 1 else ""}">{supplier_card(r)}'
                    f'<div class="podium-base">מקום {r["rank"]}</div></div>'
                    for r in (ranking[1], ranking[0], ranking[2]))
                html_block(f'<div class="podium">{cells}</div>')
            else:
                html_block('<div class="sc-grid">' + "".join(supplier_card(r) for r in ranking) + "</div>")
            if len(ranking) > 1 and ranking[0]["total_score"] - ranking[1]["total_score"] < 0.02:
                st.caption(f"שימו לב: הפער מהמקום השני ({ranking[1]['name']}) קטן מ-0.02, "
                           "ושינוי קטן במשקלים יכול להפוך את הסדר.")
            for r in ranking:
                if r["low_data_warning"]:
                    lo_, hi_ = r["on_time_wilson95"]
                    st.caption(f"⚠️ {r['supplier_id']} {r['name']}: רק {r['deliveries']} אספקות, "
                               f"רווח וילסון \u2066{lo_:.0%}–{hi_:.0%}\u2069. אין מספיק נתונים כדי לקבוע שהוא אמין.")

            left, right = st.columns([1.3, 1], gap="large")
            with left:
                chart = ontime_chart(result)
                if chart is not None:
                    st.markdown("**עמידה בזמנים** · נקודה = בפועל, קו = רווח וילסון 95%")
                    st.altair_chart(chart, width="stretch")
                    st.caption("ציון העמידה בזמנים הוא הגבול התחתון של רווח וילסון, כדי שספק עם מעט "
                               "אספקות לא יקבל ציון גבוה רק בזכות מזל.")
            with right:
                st.markdown(f"**ספקים שנפסלו ({n_rej})**")
                if n_rej:
                    html_block('<div class="sc-grid one">'
                               + "".join(rejected_card(r) for r in result["rejected"]) + "</div>")
                else:
                    st.caption("אף ספק לא נפסל.")
            with st.expander("📋 טבלת הדירוג המלאה"):
                st.dataframe(style_rejected(ranking_table(result)), hide_index=True, width="stretch")

    with st.container(border=True, key="step4"):
        html_block('<div class="step-h"><span>4</span><b>טיוטת הזמנה</b><small>נוצרת רק אחרי אישור שלכם</small></div>')
        if ranking:
            top = ranking[0]
            if st.button(f"📝 הכן טיוטה: {int(qty):,} יח' {item} מ-{top['name']}", type="primary"):
                ss.wiz_result = None
                ss.wiz_pending = {"supplier_id": top["supplier_id"], "item": item, "qty": int(qty),
                                  "need_by": need_by.isoformat(),
                                  "reason": f"מקום 1 באשף, ציון כולל {top['total_score']:.3f}"}
            if ss.wiz_pending:
                ok, no = approval_box("approval_wiz", ss.wiz_pending)
                if ok:
                    try:
                        ss.wiz_result = tools.draft_purchase_order(**ss.wiz_pending)
                    except Exception:
                        ss.wiz_result = {"error": "יצירת הטיוטה נכשלה."}
                    ss.wiz_pending = None
                    st.rerun()
                if no:
                    ss.wiz_pending = None
                    st.rerun()
            if ss.wiz_result:
                if "error" in ss.wiz_result:
                    st.error(f"הטיוטה לא נוצרה: {ss.wiz_result['error']}")
                else:
                    st.success(f"✅ נוצרה טיוטה {ss.wiz_result['draft_id']}. "
                               "אפשר לראות אותה בלשונית \"טיוטות הזמנה\".")
        else:
            st.caption("אין ספק מומלץ, ולכן אין ממה ליצור טיוטה.")

    done4 = bool(ss.wiz_result and "draft_id" in ss.wiz_result)
    with stepper:
        html_block('<div class="stepper"><div class="done">פרטי ההזמנה</div><div class="done">מה חשוב לכם</div>'
                   f'<div class="{"done" if ranking else "now"}">ההמלצה</div>'
                   f'<div class="{"done" if done4 else ("now" if ranking else "")}">טיוטת הזמנה</div></div>')


# ------------------------------------------------------------------ לשונית 1: שיחה
with tab_chat:
    if not ss.messages and not ss.pending:
        html_block("""
            <div class="welcome"><b>👋 שלום! אני הסוכן שעוזר לבחור ספק.</b>
            <span>שאלו בשפה חופשית, או התחילו מאחת הדוגמאות. בכל תשובה אפשר לפתוח את "צעדי הסוכן" ולראות אילו כלים הופעלו ומה הם החזירו. את משקלי הקריטריונים קובעים בלשונית "אשף בחירת ספק".</span></div>
        """)
        st.markdown('<div class="examples-h">שאלות לדוגמה</div>', unsafe_allow_html=True)
        for i, (col, (icon, tag, q)) in enumerate(zip(st.columns(len(EXAMPLES)), EXAMPLES)):
            with col:
                label = q.replace("-", "\u2011")  # מקף שלא נשבר, כדי ש-P-200 לא יתפצל בין שורות
                if st.button(f"{icon} **{tag}**\n\n{label}", width="stretch", key=f"ex_{i}"):
                    ss.queued = q

    for i, m in enumerate(ss.messages):
        with st.chat_message(m["role"], avatar="🧑‍💼" if m["role"] == "user" else "🤖"):
            if m.get("error"):
                st.warning(m["content"])
                if m.get("detail"):  # הקוד הטכני, כדי שאפשר יהיה לאבחן תקלה בלי לוג השרת
                    st.caption(f"פרטים טכניים: {m['detail'][:200]}")
                    other = agent.fallback_model(m["detail"], m["model"])
                    if other and i == len(ss.messages) - 1:
                        st.button(f"🔄 נסו שוב עם {agent.model_label(other)}", type="primary", key="retry_other",
                                  on_click=retry_with, args=(other,))
            else:
                st.markdown(agent.format_answer(m["content"]) if m["role"] == "assistant"
                            else agent.fix_direction(m["content"]))
                if m.get("model"):
                    after = f", אחרי ש-{agent.model_label(m['retry_from'])} לא ענה" if m.get("retry_from") else ""
                    st.caption(f"ענה: {agent.model_label(m['model'])}{after}")
            show_step_results(m.get("steps", []))

    # אישור לפני פעולת כתיבה
    if ss.pending:
        ok, no = approval_box("approval", ss.pending["args"])
        if ok:
            try:
                res = agent.execute_pending(ss.pending)
            except Exception:
                res = {"error": "יצירת הטיוטה נכשלה."}
            if "error" in res:
                ss.messages.append({"role": "assistant", "error": True,
                                    "content": f"הטיוטה לא נוצרה: {res['error']}"})
            else:
                ss.messages.append({"role": "assistant", "content":
                                    f"✅ נוצרה טיוטה **{res['draft_id']}**: {_qty(res['qty'])} יחידות "
                                    f"{res['item']} מספק {res['supplier_id']}. אפשר לראות אותה בלשונית \"טיוטות הזמנה\"."})
            ss.pending = None
            st.rerun()
        if no:
            ss.messages.append({"role": "assistant", "content": "הפעולה בוטלה. לא נוצרה טיוטה."})
            ss.pending = None
            st.rerun()

    typed = st.chat_input("שאלו על ספק, פריט או הזמנה…")
    question = typed or ss.queued
    if question:
        ss.queued = None
        with st.chat_message("user", avatar="🧑‍💼"):
            st.markdown(agent.fix_direction(question))
        history = [{"role": m["role"], "content": m["content"]}
                   for m in ss.messages if not m.get("error")]
        ss.messages.append({"role": "user", "content": question})
        # המשקלים נשלחים לסוכן רק אם המשתמש שינה אותם. במצב ברירת המחדל השאלה זהה
        # לשאלה בסט ההערכה, כך שהאפליקציה וההערכה מתנהגות אותו דבר.
        weights_note = ""
        if weights and any(abs(weights[c] - DEFAULT_W[c]) > 1e-6 for c in DEFAULT_W):
            weights_note = ("\n\n(אם תפעיל את rank_suppliers, השתמש במשקלים שהמשתמש בחר בממשק: "
                            + json.dumps(weights) + ")")
        with st.chat_message("assistant", avatar="🤖"):
            note = agent.CONFIG["models"][model_key].get("note_he", "")
            with st.spinner("הסוכן עובד…" + (f" ({note})" if note else ""), show_time=True):
                try:
                    out = agent.run_agent(question + weights_note, history=history, model_key=model_key)
                except Exception as e:  # לא מציגים traceback למשתמש
                    out = {"answer": "", "steps": [], "pending_action": None, "error": str(e)}
        if out.get("error"):
            ss.messages.append({"role": "assistant", "error": True, "steps": out.get("steps", []),
                                "content": friendly_error(out["error"]), "detail": out["error"], "model": model_key})
        else:
            ss.messages.append({"role": "assistant", "content": out["answer"] or "(אין תשובה)",
                                "steps": out.get("steps", []), "model": model_key, "retry_from": ss.retry_from})
            ss.pending = out.get("pending_action")
        ss.retry_from = None
        st.rerun()


# ------------------------------------------------------------------ לשונית 3: טיוטות
with tab_drafts:
    html_block('<div class="section-h"><h3>טיוטות הזמנה</h3>'
               '<p>נוצרות רק אחרי לחיצה על "אשר". אלה טיוטות בלבד, הן לא נשלחות לספק.</p></div>')
    path = tools.DATA / "purchase_orders.csv"
    if path.exists():
        drafts = pd.read_csv(path)
        names = {s["supplier_id"]: s["name"] for s in tools._read("suppliers.csv")}
        cards = "".join(f"""
            <div class="sc dr"><div class="sc-head"><span class="sc-medal">📝</span>
              <div><b>{html.escape(str(r['draft_id']))}</b><small>נוצרה {pd.to_datetime(r['created']):%d.%m.%Y}</small></div>
              <span class="dr-st">טיוטה</span></div>
            <div class="sc-stats"><div><small>ספק</small><b>{html.escape(names.get(r['supplier_id'], str(r['supplier_id'])))}</b></div>
              <div><small>פריט</small><b>{html.escape(str(r['item']))}</b></div><div><small>כמות</small><b>{int(r['qty']):,}</b></div></div>
            <small class="dr-reason">💬 {html.escape(agent.format_answer(str(r.get('reason', ''))))}</small></div>
        """ for _, r in drafts.iloc[::-1].iterrows())  # החדשה ראשונה
        st.download_button("⬇️ הורדה לאקסל (CSV)", tools.drafts_csv(), file_name="purchase_order_drafts.csv",
                           mime="text/csv", type="primary", on_click="ignore", key="drafts_dl")
        html_block(f'<div class="sc-grid drafts">{cards}</div>')
        with st.expander("📋 תצוגת טבלה"):
            table = drafts.assign(created=pd.to_datetime(drafts["created"]).dt.strftime("%d.%m.%Y"),
                                  qty=drafts["qty"].map("{:,}".format))
            st.dataframe(table.rename(columns={"draft_id": "מספר טיוטה", "created": "נוצרה", "supplier_id": "ספק",
                                                "item": "פריט", "qty": "כמות", "reason": "נימוק"}),
                         hide_index=True, width="stretch")
    else:
        html_block('<div class="empty"><div>📭</div><b>עדיין לא נוצרו טיוטות הזמנה</b>'
                   '<span>בקשו מהסוכן או מהאשף ליצור טיוטה, ואשרו אותה.</span></div>')
