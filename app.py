"""אפליקציית Streamlit לסוכן הערכת הספקים.

הרצה מקומית:  streamlit run app.py

שלוש לשוניות:
  1. שיחה עם הסוכן  - שדה שאלה, כפתורי דוגמה, צעדי הסוכן, אישור לפני יצירת טיוטה.
  2. דירוג ספקים    - טופס + מחוונים למשקלים, טבלת דירוג וגרף עמידה בזמנים עם רווח וילסון.
                       הדירוג מחושב ישירות בכלי rank_suppliers, בלי מודל, ולכן מתעדכן מיד.
  3. טיוטות הזמנה   - מה שנכתב לקובץ אחרי לחיצה על "אשר".
"""
import json
import os
import re
from datetime import timedelta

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

# ------------------------------------------------------------------ עיצוב RTL
st.markdown(
    """
    <style>
    .stApp, .stMarkdown, .stChatMessage, .stTextInput, .stSelectbox, .stNumberInput,
    .stDateInput, .stSlider, .stAlert, [data-testid="stSidebar"], .stTabs, label, p, li, h1, h2, h3 {
        direction: rtl; text-align: right;
    }
    code, pre, .stCode, [data-testid="stJson"] { direction: ltr; text-align: left; }
    [data-testid="stChatMessageAvatarUser"], [data-testid="stChatMessageAvatarAssistant"] { margin-left: .5rem; }
    .rec-card { border: 2px solid #2e7d32; border-radius: 10px; padding: 1rem 1.2rem; background: #f1f8f2; }
    .rec-card.warn { border-color: #ef6c00; background: #fff6ec; }
    </style>
    """,
    unsafe_allow_html=True,
)

CRITERIA_HE = {"price": "מחיר", "on_time": "עמידה בזמנים", "quality": "איכות", "lead_time": "זמן אספקה"}
EXAMPLES = [
    "איזה ספק לבחור ל-500 יחידות של P-200 עד 1.1.2027?",
    "מה אחוז האספקות בזמן של Alpha Components?",
    "השווה בין Alpha ל-Beta על P-200, 500 יחידות עד 15.1.2027",
    "איזה ספק הכי אמין בזמנים ל-P-200, 500 יחידות עד 1.1.2027?",
    "האם Beta Industries עומדת לפשוט רגל?",
]
ERROR_MESSAGES = {
    "rate_limit": "הגענו למגבלת הקצב של ספק המודל (שגיאה 429). חכו דקה ונסו שוב, או בחרו מודל אחר בסרגל הצד.",
    "max_steps": "הסוכן לא הגיע לתשובה סופית במספר הצעדים המותר. נסו לנסח את השאלה בצורה ממוקדת יותר.",
    "missing_key": "חסר מפתח API למודל שנבחר. הוסיפו אותו לקובץ ‎.env (מקומית) או ל-Secrets (בענן).",
    "api_error": "ספק המודל החזיר שגיאה. נסו שוב בעוד רגע, או בחרו מודל אחר בסרגל הצד.",
    "unknown": "משהו השתבש בזמן הריצה. נסו שוב.",
}


def friendly_error(err: str) -> str:
    if err.startswith("rate_limit"):
        return ERROR_MESSAGES["rate_limit"]
    if err.startswith("max_steps"):
        return ERROR_MESSAGES["max_steps"]
    if err.startswith("api_error"):
        return ERROR_MESSAGES["api_error"]
    if err.startswith("Missing environment variable"):
        return ERROR_MESSAGES["missing_key"]
    return ERROR_MESSAGES["unknown"]


# ------------------------------------------------------------------ מצב
ss = st.session_state
ss.setdefault("messages", [])      # [{"role", "content", "steps"?, "error"?}]
ss.setdefault("pending", None)     # פעולה שממתינה לאישור
ss.setdefault("queued", None)      # שאלה מכפתור דוגמה


def reset_chat():
    ss.messages, ss.pending, ss.queued = [], None, None


# ------------------------------------------------------------------ סרגל צד
with st.sidebar:
    st.header("הגדרות")
    model_keys = list(agent.CONFIG["models"])
    model_key = st.selectbox(
        "מודל", model_keys, index=model_keys.index(agent.CONFIG["default"]),
        help="החלפת מודל היא שינוי בהגדרה בלבד (models.json), בלי שינוי בקוד.",
    )
    st.button("🔄 שיחה חדשה", on_click=reset_chat, width="stretch")

    st.subheader("משקלי הקריטריונים")
    raw_w = {c: st.slider(CRITERIA_HE[c], 0.0, 1.0, tools_default, 0.05, key=f"w_{c}")
             for c, tools_default in {"price": 0.4, "on_time": 0.3, "quality": 0.2, "lead_time": 0.1}.items()}
    total_w = sum(raw_w.values())
    if total_w == 0:
        st.error("לפחות משקל אחד חייב להיות גדול מ-0.")
        weights = None
    else:
        weights = {c: round(v / total_w, 3) for c, v in raw_w.items()}
        st.caption("אחרי נרמול (סכום 1): " + " · ".join(f"{CRITERIA_HE[c]} {v:.0%}" for c, v in weights.items()))

    st.divider()
    st.caption(f"תאריך הנתונים: {tools.TODAY:%d.%m.%Y}. הנתונים סינתטיים.")
    st.caption("האפליקציה רצה בשכבה חינמית ו\"נרדמת\" כשאין שימוש. הטעינה הראשונה יכולה לקחת עשרות שניות.")

st.title("📦 סוכן הערכת ספקים")
st.caption("עוזר לקניין לבחור ספק להזמנה: מסנן הצעות לפי דרישות חובה, מדרג לפי משקלים, ומסביר את ההמלצה.")

tab_chat, tab_rank, tab_drafts = st.tabs(["💬 שיחה עם הסוכן", "📊 דירוג ספקים", "📝 טיוטות הזמנה"])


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
    return text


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
            "PPM פגומים": _fmt(r["defect_ppm"]),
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
        return ["color: #9e9e9e; background-color: #f5f5f5" if gray else ""] * len(row)
    return df.style.apply(color, axis=1)


def ontime_chart(result: dict):
    data = [{"ספק": f"{r['supplier_id']} {r['name']}", "בזמן": r["on_time_rate"],
             "lo": r["on_time_wilson95"][0], "hi": r["on_time_wilson95"][1],
             "אספקות": r["deliveries"]} for r in result.get("ranking", [])]
    if not data:
        return None
    df = pd.DataFrame(data)
    base = alt.Chart(df).encode(y=alt.Y("ספק:N", sort="-x", title=None))
    bars = base.mark_bar(color="#90caf9").encode(
        x=alt.X("בזמן:Q", scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%"),
                title="אחוז אספקות בזמן, עם רווח וילסון 95%"),
        tooltip=["ספק", alt.Tooltip("בזמן:Q", format=".0%"), "אספקות",
                 alt.Tooltip("lo:Q", format=".0%"), alt.Tooltip("hi:Q", format=".0%")])
    err = base.mark_rule(color="#0d47a1", strokeWidth=2).encode(x="lo:Q", x2="hi:Q")
    return (bars + err).properties(height=40 * len(df) + 40)


def show_step_results(steps: list):
    """טבלה/גרף לתוצאות שהן רשימה או מספרים, ואזור נפתח עם כל צעדי הסוכן."""
    for s in steps:
        res = s["result"]
        if s["tool"] == "rank_suppliers" and isinstance(res, dict) and res.get("ranking") is not None:
            st.dataframe(style_rejected(ranking_table(res)), hide_index=True, width="stretch")
            chart = ontime_chart(res)
            if chart is not None:
                st.altair_chart(chart, width="stretch")
        elif s["tool"] == "get_supplier_kpis" and isinstance(res, dict) and "error" not in res:
            lo, hi = res["on_time_wilson95"]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("ספק", res["name"])
            c2.metric("בזמן", f"{res['on_time']}/{res['deliveries']}")
            c3.metric("רווח וילסון 95%", f"{lo:.0%}–{hi:.0%}")
            c4.metric("PPM פגומים", res["defect_ppm"] if res["defect_ppm"] is not None else "-")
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


# ------------------------------------------------------------------ לשונית 1: שיחה
with tab_chat:
    st.markdown("**שאלות לדוגמה:**")
    cols = st.columns(len(EXAMPLES))
    for col, q in zip(cols, EXAMPLES):
        if col.button(q, width="stretch"):
            ss.queued = q

    for m in ss.messages:
        with st.chat_message(m["role"]):
            if m.get("error"):
                st.warning(m["content"])
            else:
                st.markdown(m["content"])
            show_step_results(m.get("steps", []))

    # אישור לפני פעולת כתיבה
    if ss.pending:
        a = ss.pending["args"]
        with st.container(border=True):
            st.markdown("### ✋ נדרש אישור לפני יצירת טיוטת הזמנה")
            st.markdown(f"ספק: **{a.get('supplier_id')}** · פריט: **{a.get('item')}** · "
                        f"כמות: **{a.get('qty')}**  \nנימוק: {a.get('reason', '')}")
            b1, b2 = st.columns(2)
            if b1.button("✅ אשר", type="primary", width="stretch"):
                try:
                    res = agent.execute_pending(ss.pending)
                except Exception:
                    res = {"error": "יצירת הטיוטה נכשלה."}
                if "error" in res:
                    ss.messages.append({"role": "assistant", "error": True,
                                        "content": f"הטיוטה לא נוצרה: {res['error']}"})
                else:
                    ss.messages.append({"role": "assistant", "content":
                                        f"✅ נוצרה טיוטה **{res['draft_id']}**: {res['qty']} יחידות "
                                        f"{res['item']} מספק {res['supplier_id']}. אפשר לראות אותה בלשונית \"טיוטות הזמנה\"."})
                ss.pending = None
                st.rerun()
            if b2.button("❌ בטל", width="stretch"):
                ss.messages.append({"role": "assistant", "content": "הפעולה בוטלה. לא נוצרה טיוטה."})
                ss.pending = None
                st.rerun()

    typed = st.chat_input("שאלו על ספק, פריט או הזמנה…")
    question = typed or ss.queued
    if question:
        ss.queued = None
        with st.chat_message("user"):
            st.markdown(question)
        history = [{"role": m["role"], "content": m["content"]}
                   for m in ss.messages if not m.get("error")]
        ss.messages.append({"role": "user", "content": question})
        # המשקלים נשלחים לסוכן רק אם המשתמש שינה אותם. במצב ברירת המחדל השאלה זהה
        # לשאלה בסט ההערכה, כך שהאפליקציה וההערכה מתנהגות אותו דבר.
        default_w = {"price": 0.4, "on_time": 0.3, "quality": 0.2, "lead_time": 0.1}
        weights_note = ""
        if weights and any(abs(weights[c] - default_w[c]) > 1e-6 for c in default_w):
            weights_note = ("\n\n(אם תפעיל את rank_suppliers, השתמש במשקלים שהמשתמש בחר בממשק: "
                            + json.dumps(weights) + ")")
        with st.chat_message("assistant"):
            with st.spinner("הסוכן עובד…"):
                try:
                    out = agent.run_agent(question + weights_note, history=history, model_key=model_key)
                except Exception as e:  # לא מציגים traceback למשתמש
                    out = {"answer": "", "steps": [], "pending_action": None, "error": str(e)}
        if out.get("error"):
            ss.messages.append({"role": "assistant", "error": True, "steps": out.get("steps", []),
                                "content": friendly_error(out["error"])})
        else:
            ss.messages.append({"role": "assistant", "content": out["answer"] or "(אין תשובה)",
                                "steps": out.get("steps", [])})
            ss.pending = out.get("pending_action")
        st.rerun()


# ------------------------------------------------------------------ לשונית 2: דירוג
with tab_rank:
    items = sorted({q["item"] for q in tools._read("quotes.csv")})
    c1, c2, c3 = st.columns(3)
    item = c1.selectbox("פריט", items, index=items.index("P-200") if "P-200" in items else 0)
    qty = c2.number_input("כמות", min_value=1, value=500, step=50)
    need_by = c3.date_input("תאריך נדרש", value=tools.TODAY + timedelta(days=31),
                            min_value=tools.TODAY + timedelta(days=1), format="DD/MM/YYYY")
    if weights is None:
        st.info("כל המשקלים 0. הגדירו משקל בסרגל הצד.")
    else:
        result = tools.rank_suppliers(item, int(qty), need_by.isoformat(), weights)
        if "error" in result:
            st.error(result["error"])
        else:
            ranking = result["ranking"]
            if ranking:
                top = ranking[0]
                warn = top["low_data_warning"]
                lo, hi = top["on_time_wilson95"]
                # HTML בשורה אחת: שורות מוזחות בתוך markdown מוצגות כבלוק קוד
                card = (
                    f'<div class="rec-card{" warn" if warn else ""}">'
                    f"<h3>המלצה: {top['supplier_id']} {top['name']}</h3>"
                    f"ציון כולל {top['total_score']:.3f} · {top['unit_price']:.2f} ליחידה "
                    f"({top['total_price']:,.0f} סה\"כ) · זמן אספקה {top['lead_time_days']} ימים · "
                    f"בזמן {top['on_time_rate']:.0%} (רווח וילסון {lo:.0%}–{hi:.0%}, "
                    f"{top['deliveries']} אספקות)"
                    + ("<br><b>⚠️ מעט נתונים על הספק הזה. ההערכה לא אמינה.</b>" if warn else "")
                    + "</div>"
                )
                st.markdown(card, unsafe_allow_html=True)
                if len(ranking) > 1 and ranking[0]["total_score"] - ranking[1]["total_score"] < 0.02:
                    st.caption(f"שימו לב: הפער מהמקום השני ({ranking[1]['name']}) קטן מ-0.02, "
                               "ושינוי קטן במשקלים יכול להפוך את הסדר.")
            else:
                st.warning("אין אף ספק שעומד בכל דרישות החובה.")
            for r in ranking:
                if r["low_data_warning"]:
                    lo_, hi_ = r["on_time_wilson95"]
                    st.caption(f"⚠️ {r['supplier_id']} {r['name']}: רק {r['deliveries']} אספקות, "
                               f"רווח וילסון {lo_:.0%}–{hi_:.0%}. אין מספיק נתונים כדי לקבוע שהוא אמין.")
            st.dataframe(style_rejected(ranking_table(result)), hide_index=True, width="stretch")
            chart = ontime_chart(result)
            if chart is not None:
                st.altair_chart(chart, width="stretch")
            st.caption("ציון העמידה בזמנים הוא הגבול התחתון של רווח וילסון, כדי שספק עם מעט אספקות "
                       "לא יקבל ציון גבוה רק בזכות מזל.")


# ------------------------------------------------------------------ לשונית 3: טיוטות
with tab_drafts:
    path = tools.DATA / "purchase_orders.csv"
    if path.exists():
        st.dataframe(pd.read_csv(path), hide_index=True, width="stretch")
    else:
        st.info("עדיין לא נוצרו טיוטות הזמנה. בקשו מהסוכן ליצור טיוטה ואשרו אותה.")
