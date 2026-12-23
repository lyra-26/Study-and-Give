import base64, datetime, hashlib, json, re, sqlite3,time 
import streamlit as st
from google import genai
from google.genai import types
import os

MODEL = "gemini-helium"  
FALLBACK_MODEL = "gemini-3.5-flash-lite" 
GRADES = ["6th grade", "7th grade", "8th grade", "9th grade", "10th grade",
          "11th grade", "12th grade", "College"]  
DAILY_CAP = 20          
POINT_VALUE = 0.01      
api_key, key_problem = None, ""
try:
    api_key = st.secrets["GEMINI_API_KEY"]        
except Exception as e:
    key_problem = str(e)
    api_key = os.environ.get("GEMINI_API_KEY")    
if not api_key:
    st.error("The API key wasn't found. Check the Secrets box in the app settings.")
    st.caption(f"Detail: {key_problem}")
    st.stop()
client = genai.Client(api_key=api_key)

st.markdown("""
<style>
[data-testid="stToolbar"], [data-testid="stDecoration"], footer { display: none; }
header { background: transparent; }
.block-container { max-width: 720px; padding-top: 1.5rem; padding-bottom: 6rem; }

h1 {
    text-align: center;
    background: linear-gradient(90deg, #2DD4BF, #FFB74D);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
}
.stButton > button {
    border-radius: 14px; font-weight: 600; padding: 0.5rem 1.5rem;
    transition: transform 0.15s ease, box-shadow 0.15s ease;
}
.stButton > button:hover {
    transform: translateY(-2px);
    box-shadow: 0 6px 16px rgba(45, 212, 191, 0.35);
}
[data-testid="stMetric"] {
    background: #1A2133; border: 1px solid #2A3550;
    border-radius: 16px; padding: 0.8rem 1rem;
}
[data-testid="stMetricValue"] { color: #FFB74D; }
[data-testid="stAlert"] { border-radius: 14px; }

[data-baseweb="tab-list"] {
    position: fixed; bottom: 0; left: 0; right: 0; z-index: 999;
    background: #1A2133; justify-content: space-around;
    padding: 0.4rem 0; border-top: 1px solid #2A3550;
}
</style>
""", unsafe_allow_html=True)

db = sqlite3.connect("impact.db", check_same_thread=False)
db.execute(
    "CREATE TABLE IF NOT EXISTS donations "
    "(user TEXT, qid TEXT, amount REAL, day TEXT, UNIQUE(user, qid))"
)
db.execute("CREATE TABLE IF NOT EXISTS profiles (user TEXT PRIMARY KEY, grade TEXT)")

def get_grade(user):
    row = db.execute("SELECT grade FROM profiles WHERE user=?", (user,)).fetchone()
    return row[0] if row else None

def save_grade(user, grade):
    db.execute("INSERT OR REPLACE INTO profiles VALUES (?,?)", (user, grade))
    db.commit()
    
def today():
    return datetime.date.today().isoformat()

def count_today(user):
    return db.execute(
        "SELECT COUNT(*) FROM donations WHERE user=? AND day=?", (user, today())
    ).fetchone()[0]

def total_impact(user):
    return db.execute(
        "SELECT COALESCE(SUM(amount),0) FROM donations WHERE user=?", (user,)
    ).fetchone()[0]

def record_donation(user, qid):
    db.execute(
        "INSERT OR IGNORE INTO donations VALUES (?,?,?,?)",
        (user, qid, POINT_VALUE, today()),
    )
    db.commit()


def file_block(f):
    """Turn an uploaded PDF or photo into a part Gemini can read directly."""
    return types.Part.from_bytes(data=f.getvalue(), mime_type=f.type)

def ask_json(system, content):
    """Send a request and parse the JSON reply.
    `content` is a list of file parts and {"type": "text", "text": ...} dicts."""
    parts = [c["text"] if isinstance(c, dict) else c for c in content]
    grade = st.session_state.get("grade") or "high school"  
    config = types.GenerateContentConfig(
        system_instruction=system + f" The student is in {grade}. "
                                    "Match vocabulary and difficulty to that level.",
        response_mime_type="application/json",
    )
    last_error = None
    for model in (MODEL, FALLBACK_MODEL):          
        for attempt in range(3):                   
            try:
                res = client.models.generate_content(model=model, contents=parts, config=config)
                text = re.sub(r"^```(?:json)?|```$", "", res.text.strip(), flags=re.M).strip()
                return json.loads(text)
            except Exception as e:
                last_error = e
                busy = "503" in str(e) or "UNAVAILABLE" in str(e)
                if busy and attempt < 2:
                    time.sleep(2 * (attempt + 1))  
                    continue
                break                              
    st.error("The AI is busy or the free limit was reached. Wait a minute and try again.")
    st.caption(f"Technical detail: {last_error}")
    st.stop()

st.title("📚 Study & Give")
with st.expander("Profile", expanded=True):
    pc1, pc2 = st.columns(2)
    user = pc1.text_input("Your name", value="student1").strip() or "student1"
    saved = get_grade(user)  
    grade = pc2.selectbox("Your grade level", GRADES,
                          index=GRADES.index(saved) if saved in GRADES else None,
                          placeholder="Choose your grade", key=f"grade_{user}")
if grade and grade != saved:
    save_grade(user, grade)      
st.session_state["grade"] = grade  
if grade is None:
    st.info("👋 Pick your grade level so the questions and hints fit you!")
    st.stop()  
st.caption(f"Welcome back, {user}! Every right answer helps someone learn. 💚")
used = count_today(user)
c1, c2 = st.columns(2)
c1.metric("Today", f"{used} / {DAILY_CAP}")
c2.metric("Impact", f"${total_impact(user):.2f}")
st.caption("Impact is pledged, not paid, until a sponsor funds the pool.")

tab_guide, tab_quiz, tab_hw, tab_proj = st.tabs(
    ["📖 Study Guide", "🎯 Quiz", "✏️ Homework", "🛠️ Projects"]
)


with tab_guide:
    notes = st.file_uploader("Upload notes (PDF or photo)", type=["pdf", "png", "jpg", "jpeg"])
    if notes and st.button("Make my study guide"):
        with st.spinner("Reading your notes..."):
            st.session_state.guide = ask_json(
                "You are a study-guide generator. Use ONLY the student's notes. "
                "Make 10 multiple-choice questions with 4 choices each. Return JSON only. DO NOT include any answers in the questions.",
                [file_block(notes), {"type": "text", "text":
                    'Return {"summary":"","key_terms":[{"term":"","definition":""}],'
                    '"questions":[{"q":"","choices":["","","",""],"answer_index":0,"explanation":""}]}'}],
            )
        st.session_state.qi = 0        
        st.session_state.result = None
    g = st.session_state.get("guide")
    if g:
        with st.container(border=True):
            st.subheader("Summary")
            st.write(g["summary"])
        with st.container(border=True):
            st.subheader("Key terms")
            for t in g["key_terms"]:
                st.markdown(f"**{t['term']}**: {t['definition']}")

with tab_quiz:
    g = st.session_state.get("guide")
    if not g:
        st.info("Make a study guide first.")
    else:
        qs, i = g["questions"], st.session_state.get("qi", 0)
        if i >= len(qs):
            st.success("Quiz finished! Upload new notes for another round.")
        else:
            q = qs[i]
            st.progress(i / len(qs))
            with st.container(border=True):
                st.write(f"**Question {i+1} of {len(qs)}**")
                st.write(q["q"])
                pick = st.radio("Choose one", q["choices"], index=None, key=f"pick_{i}")
                res = st.session_state.get("result")
                if res is None and st.button("Submit answer") and pick is not None:
                    correct = q["choices"].index(pick) == q["answer_index"]
                    qid = hashlib.md5(q["q"].encode()).hexdigest()
                    eligible = correct and count_today(user) < DAILY_CAP
                    if eligible:
                        record_donation(user, qid)
                    st.session_state.result = {"correct": correct, "eligible": eligible}
                    st.rerun()
                if res:
                    if res["correct"]:
                        st.success("Correct! " + ("+ impact added 💚" if res["eligible"]
                                   else "(Daily donation limit reached, keep practicing!)"))
                        if res["eligible"]:
                            st.balloons()
                    else:
                        st.error("Not quite.")
                    st.info(q["explanation"])
                    if st.button("Next question"):
                        st.session_state.qi = i + 1
                        st.session_state.result = None
                        st.rerun()


with tab_hw:
    with st.container(border=True):
        hw_file = st.file_uploader("Upload a photo of your homework", type=["png", "jpg", "jpeg"], key="hw")
        subject = st.text_input("Subject (optional)")
        if hw_file and st.button("Check my work"):
            for k in [k for k in st.session_state if k.startswith("hint_")]:
                del st.session_state[k]      # clear old hint progress
            with st.spinner("Checking..."):
                st.session_state.hw = ask_json(
                    "You check student homework. Split the work into numbered steps and mark each "
                    "'correct' or 'wrong'. For wrong steps give exactly 3 hints, from vague to specific. "
                    "NEVER state the correct answer, the corrected step, or the final result. Return JSON only.",
                    [file_block(hw_file), {"type": "text", "text":
                        f"Subject: {subject}. Return "
                        '{"steps":[{"n":1,"work":"","status":"correct","hints":[]}],"overall":""}'}],
                )
    hw = st.session_state.get("hw")
    if hw:
        for s in hw["steps"]:
            if s["status"] == "correct":
                st.success(f"Step {s['n']}: {s['work']}")
            else:
                st.error(f"Step {s['n']}: {s['work']}")      # the highlighted wrong part
                key = f"hint_{s['n']}"
                shown = st.session_state.get(key, 0)
                for h in s["hints"][:shown]:
                    st.info(h)
                if shown < len(s["hints"]) and st.button("Show a hint", key=f"btn_{s['n']}"):
                    st.session_state[key] = shown + 1
                    st.rerun()
        st.caption(hw["overall"])


with tab_proj:
    with st.container(border=True):
        desc = st.text_area("Describe your project (engineering, architecture, etc.)")
        level = grade  
        want_tl = st.checkbox("Include a timeline")
        if desc and st.button("Plan it"):
            with st.spinner("Planning..."):
                st.session_state.plan = ask_json(
                "You help students plan projects. Give realistic, low-cost materials, an honest time "
                "estimate, and safety notes (flag anything needing adult supervision). Create a detailed plan but DO NOT tell them what exactly to do. Give only guidance. Return JSON only.",
                [{"type": "text", "text":
                    f"Project: {desc}\nGrade level: {level}\nTimeline wanted: {want_tl}\n"
                    'Return {"materials":[{"item":"","qty":"","note":""}],"estimated_hours":0,'
                    '"safety":"","timeline":[{"phase":"","days":0,"tasks":[""]}]}'}],
            )
    p = st.session_state.get("plan")
    if p:
        with st.container(border=True):
            st.subheader(f"Estimated time: about {p['estimated_hours']} hours")
            st.markdown("**Materials**")
            for m in p["materials"]:
                st.markdown(f"- **{m['item']}** ({m['qty']}): {m['note']}")
            st.warning(p["safety"])
        if want_tl and p.get("timeline"):
            with st.container(border=True):
                st.subheader("Timeline")
                for ph in p["timeline"]:
                    st.markdown(f"**{ph['phase']}** ({ph['days']} days)")
                    for t in ph["tasks"]:
                        st.markdown(f"- {t}") 
