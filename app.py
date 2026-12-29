
             
import streamlit as st
import io
import docx
import fitz
import pytesseract
from PIL import Image, ImageOps
import re
from pathlib import Path
import faiss
from sentence_transformers import SentenceTransformer
from datetime import date
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table
import smtplib
from email.message import EmailMessage


st.set_page_config(
    page_title="Thyroid-care AI assistant",
    page_icon="🩺",
    layout="wide"
)


# ===== DOCUMENTS =====

def ocr(data):
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    return pytesseract.image_to_string(ImageOps.grayscale(img))


def extract_text(name, data):
    ext = name.lower().rsplit(".", 1)[-1]

    if ext == "pdf":
        pages = []
        with fitz.open(stream=data, filetype="pdf") as pdf:
            for page in pdf:
                text = page.get_text(sort=True)

                if len(text.strip()) < 30:
                    text = ocr(
                        page.get_pixmap(dpi=250).tobytes("png")
                    )

                pages.append(text)

        return "\n".join(pages)

    if ext == "docx":
        d = docx.Document(io.BytesIO(data))
        rows = [
            " | ".join(c.text for c in r.cells)
            for t in d.tables
            for r in t.rows
        ]
        return "\n".join(
            [p.text for p in d.paragraphs] + rows
        )

    if ext in ("png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp"):
        return ocr(data)

    return data.decode("utf-8", errors="ignore")


# ===== RAG =====

KNOWLEDGE = """
The thyroid is a butterfly-shaped gland at the front of the neck.
Its hormones T4 and T3 control how the body uses energy.
TSH from the pituitary gland tells the thyroid how much to make.

Primary hypothyroidism (underactive): usually high TSH with low
free T4. Symptoms include tiredness, feeling cold, weight gain,
dry skin and constipation. Standard management is thyroid hormone
replacement, monitored by a doctor with blood tests.

Hyperthyroidism (overactive): usually low TSH with high T4 or T3.
Symptoms include weight loss, fast heartbeat, heat intolerance,
tremor and anxiety. Management options include antithyroid
medicine, radioactive iodine or surgery, chosen by a specialist.

Subclinical disease: TSH is outside its range but T4 and T3 are normal.
It is often rechecked after some weeks or months.

Other tests include thyroid antibodies (TPO, TRAb) and ultrasound.
Pregnancy, age, illness, biotin and some medicines can change results.
Ranges differ between laboratories.

TSH means thyroid stimulating hormone. It is made by the pituitary
gland and is usually the first thyroid blood test.

T4 (thyroxine) is the main hormone made by the thyroid.
Free T4 is the part that is not bound to proteins.

T3 (triiodothyronine) is the more active thyroid hormone.
It is often checked when an overactive thyroid is suspected.

Common thyroid symptoms include changes in weight, tiredness,
feeling too hot or cold, changes in heartbeat, mood changes
and neck swelling.
"""


@st.cache_resource(show_spinner="Loading medical knowledge...")
def index():
    model = SentenceTransformer(
        "sentence-transformers/all-MiniLM-L6-v2"
    )

    chunks = []

    texts = [KNOWLEDGE] + [
        extract_text(f.name, f.read_bytes())
        for f in Path("knowledge").glob("*")
        if f.name != "thyroid_basics.txt"
    ]

    for text in texts:
        for part in re.split(r"\n\s*\n|\n(?=[A-Z])", text):
            chunks += [
                part[i:i + 800].strip()
                for i in range(0, len(part), 800)
                if part[i:i + 800].strip()
            ]

    vectors = model.encode(
        chunks,
        normalize_embeddings=True
    )

    idx = faiss.IndexFlatIP(vectors.shape[1])
    idx.add(vectors)

    return model, idx, chunks


def retrieve(query):
    model, idx, chunks = index()

    scores, ids = idx.search(
        model.encode([query], normalize_embeddings=True),
        1
    )

    return chunks[ids[0][0]] if scores[0][0] > 0.35 else ""


# ===== LOCAL CHATBOT =====

NAMES = (
    r"\b((?:(?:free|total)\s+)?"
    r"(?:t3|t4|triiodothyronine|thyroxine)|"
    r"ft3|ft4|tsh|thyroid[\s-]stimulating hormone|anti[\s-]?tpo)\b"
)

NUM = r"\d+(?:\.\d+)?"

NOT_NAMES = {
    "hi", "hello", "hey", "yes", "no", "ok", "okay",
    "thanks", "tired", "fine", "good", "sick", "not",
    "pregnant", "worried", "help"
}


def reply(text, name, rows):
    t = text.lower().strip(" !.")

    if re.search(
        r"chest pain|faint|can.?t breathe|difficulty breathing|confus|suicid",
        t
    ):
        return (
            "This may be an emergency. Please call your local "
            "emergency number or go to the nearest hospital now.",
            name
        )

    m = re.search(
        r"(?:my name is|call me)\s+([^\W\d_]+)",
        text,
        re.I
    )

    if not m and not name:
        m = re.fullmatch(
            r"(?:i am |i'm )?([^\W\d_]{2,20})",
            text.strip(" !."),
            re.I
        )

    if m and m[1].lower() not in NOT_NAMES:
        return (
            f"Nice to meet you, {m[1].title()}! What would you like to know?",
            m[1].title()
        )

    you = f", {name}" if name else ""

    if re.fullmatch(
        r"(hi|hello|hey|good (morning|afternoon|evening))( there)?",
        t
    ):
        return (
            f"Hello{you}! Welcome. "
            + ("How can I help you?" if name else "What is your name?"),
            name
        )

    if re.match(r"(thanks|thank you|bye|goodbye)", t):
        return f"You are welcome{you}. Take care.", name

    if rows and re.search(r"my (result|report|value|test)", t):
        return "\n\n".join(explain(r) for r in rows), name

    found = retrieve(text)

    if found:
        return (
            found
            + "\n\nThis is general information. Please ask a doctor about your own case.",
            name
        )

    return (
        "Sorry, I do not have information on that. "
        "I can answer basic questions about the thyroid and its tests.",
        name
    )


def extract(text):
    rows = []

    for line in text.splitlines():
        m = re.search(NAMES, line, re.I)

        if not m:
            continue

        rest = re.sub(
            r"\([^)]*[A-Za-z][^)]*\)",
            " ",
            line[m.end():]
        ).replace(",", "")

        low = high = ""

        r = re.search(
            rf"({NUM})\s*(?:-|–|—|to)\s*({NUM})",
            rest
        )

        lim = re.search(
            rf"([<>])\s*=?\s*({NUM})",
            rest
        )

        if r:
            low, high = r[1], r[2]
            rest = rest.replace(r[0], " ")

        elif lim:
            low, high = (
                (lim[2], "") if lim[1] == ">"
                else ("", lim[2])
            )
            rest = rest.replace(lim[0], " ")

        v = re.search(
            rf"(?<![A-Za-z\d.^])({NUM})",
            rest
        )

        if v:
            unit = re.search(
                r"(?:[µμu]?IU|mIU|[pn]mol|[pnµμu]g|IU)"
                r"\s*/\s*(?:m?d?L|mL)",
                rest,
                re.I
            )

            rows.append({
                "test": m[1],
                "value": v[1],
                "unit": unit[0] if unit else "",
                "low": low,
                "high": high
            })

    return rows


def explain(r):
    return (
        f"{r['test']}: {r['value']} {r['unit']} "
        f"is {r['result'].lower()}."
    )


def sections(rows):

    def get(*keys):
        return next(
            (
                r["result"]
                for r in rows
                if any(k in r["test"].lower() for k in keys)
            ),
            None
        )

    tsh = get("tsh", "stimulating")
    t4 = get("t4", "thyroxine")
    t3 = get("t3", "triiodo")

    high = "Above range"
    low = "Below range"
    ok = "Within range"

    if tsh == high and t4 == low:
        c = (
            "This pattern can be seen with an underactive "
            "thyroid (hypothyroidism)."
        )

    elif tsh == low and high in (t4, t3):
        c = (
            "This pattern can be seen with an overactive "
            "thyroid (hyperthyroidism)."
        )

    elif tsh in (high, low) and t4 == ok and (
        tsh == high or t3 == ok
    ):
        c = (
            f"This pattern can be seen with subclinical "
            f"{'hypo' if tsh == high else 'hyper'}thyroidism."
        )

    elif tsh == ok and t4 in (ok, None) and t3 in (ok, None):
        c = "The assessed values do not show a clear thyroid problem."

    else:
        c = (
            "No clear pattern can be identified. "
            "A doctor should review these results."
        )

    return {
        "summary": f"{len(rows)} test value(s) were reviewed.",
        "explanation": "\n".join(explain(r) for r in rows),
        "conditions": c + " This is not a diagnosis.",
        "stage": "A clinical stage cannot be determined from these values alone.",
        "treatment": (
            "Depending on the cause, a doctor may advise repeat testing, "
            "hormone replacement, antithyroid treatment or specialist care."
        ),
        "next_steps": (
            "Show your original report to a doctor. Tell them your symptoms, "
            "medicines, supplements (such as biotin) and any pregnancy. "
            "Missing tests or ranges may need to be checked."
        )
    }


# ===== REPORT =====

DISCLAIMER = (
    "This report is for education only. It was created by AI and may contain errors, "
    "including errors in reading your document. It is not a diagnosis or a prescription. "
    "Please show your original report to a qualified doctor, who must make all treatment decisions."
)


def flag(value, low, high):
    """Compare values with reference ranges."""

    try:
        v = float(str(value).replace(",", ""))
    except (ValueError, TypeError):
        return "Not assessed"

    def num(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None

    lo, hi = num(low), num(high)

    if lo is None and hi is None:
        return "No reference range"

    if lo is not None and v < lo:
        return "Below range"

    if hi is not None and v > hi:
        return "Above range"

    return "Within range"


def build_pdf(patient, rows, sections):
    buf = io.BytesIO()
    s = getSampleStyleSheet()

    p = lambda t, st="BodyText": Paragraph(
        escape(str(t)).replace("\n", "<br/>"),
        s[st]
    )

    def table(data, widths):
        return Table(
            [[p(c) for c in r] for r in data],
            colWidths=widths,
            repeatRows=1,
            style=[
                ("GRID", (0, 0), (-1, -1), .5, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP")
            ]
        )

    story = [
        p("Thyroid-care AI assistant - Thyroid Summary Report", "Title"),
        p(f"Date: {date.today():%d %B %Y}"),

        p("1. Patient Information", "Heading2"),
        table(list(patient.items()), [120, 330]),

        p("2. Uploaded Report Summary", "Heading2"),
        p(sections["summary"]),

        p("3. Extracted Thyroid Test Values", "Heading2"),
        table(
            [["Test", "Value", "Unit"]]
            + [[r["test"], r["value"], r["unit"]] for r in rows],
            [200, 125, 125]
        ),

        p("4. Reference Range Comparison", "Heading2"),
        table(
            [["Test", "Low", "High", "Result"]]
            + [
                [r["test"], r["low"], r["high"], r["result"]]
                for r in rows
            ],
            [170, 80, 80, 120]
        )
    ]

    for title, key in [
        ("5. AI Explanation of Results", "explanation"),
        ("6. Possible Thyroid Conditions", "conditions"),
        ("7. Clinical Stage", "stage"),
        ("8. Treatment and Management Information", "treatment"),
        ("9. Recommended Next Steps", "next_steps")
    ]:
        story += [
            p(title, "Heading2"),
            p(sections[key])
        ]

    story += [
        p("10. Medical Disclaimer", "Heading2"),
        p(DISCLAIMER),
        Spacer(1, 12)
    ]

    SimpleDocTemplate(
        buf,
        title="Thyroid-care AI assistant Report"
    ).build(story)

    return buf.getvalue()


# ===== MAILER =====

def send_report(to, name, pdf):
    msg = EmailMessage()

    msg["Subject"] = (
        "Your Thyroid-care AI assistant Thyroid Summary Report"
    )

    msg["From"] = st.secrets["GMAIL_ADDRESS"]
    msg["To"] = to

    msg.set_content(
        f"Dear {name},\n\n"
        "Please find attached your thyroid summary report. "
        "It is for education only, so please discuss it with a qualified doctor.\n\n"
        "Kind regards,\nThyroid-care AI assistant"
    )

    msg.add_attachment(
        pdf,
        maintype="application",
        subtype="pdf",
        filename="Thyroid-care_AI_Report.pdf"
    )

    with smtplib.SMTP_SSL(
        "smtp.gmail.com",
        465,
        timeout=30
    ) as server:

        server.login(
            st.secrets["GMAIL_ADDRESS"],
            st.secrets["GMAIL_APP_PASSWORD"]
        )

        server.send_message(msg)


# ===== APP =====

state = st.session_state

state.setdefault("messages", [])
state.setdefault("name", "")


def clear_chat():
    state.messages = []
    state.name = ""


def email(to, name):
    try:
        send_report(to, name, state.pdf)
        st.success(f"Report sent to {to}")

    except Exception as e:
        st.error(
            f"Email was not sent ({type(e).__name__}). "
            "Check the address and Gmail secrets."
        )


st.title("🩺 Thyroid-care AI assistant")

st.caption(
    "Intelligent Thyroid Medical Assistant. "
    "Educational information only, not a diagnosis."
)


with st.sidebar:
    st.button("🗑️ Clear Chat", on_click=clear_chat)

    st.info(
        "No AI API is used. Answers come from built-in rules and documents."
    )


# ===== CHAT =====

chat_tab = st.container()

with chat_tab:
    st.header("💬 Chat")

    box = st.container(height=480)

    with box:
        st.chat_message("assistant").write(
            "Welcome to Thyroid-care AI assistant! "
            "Say hi, or ask me about your thyroid."
        )

        for m in state.messages:
            st.chat_message(m["role"]).write(m["content"])

    if text := st.chat_input("Type your message"):
        state.messages.append({
            "role": "user",
            "content": text
        })

        box.chat_message("user").write(text)

        answer, state.name = reply(
            text,
            state.name,
            state.get("checked")
        )

        state.messages.append({
            "role": "assistant",
            "content": answer
        })

        box.chat_message("assistant").write(answer)


# ===== PATIENT REPORT =====

report_tab = st.container()

with report_tab:
    st.header("📄 Patient Details, Report and Email")

    file = st.file_uploader(
        "Upload a thyroid report",
        type=[
            "pdf", "png", "jpg", "jpeg", "docx", "txt",
            "tif", "tiff", "bmp", "webp"
        ]
    )

    if file and st.button("Analyze report"):

        for key in ("rows", "pdf", "text", "checked", "report"):
            state.pop(key, None)

        try:
            with st.spinner("Reading your report..."):
                text = extract_text(
                    file.name,
                    file.getvalue()
                )[:15000]

                if len(text.strip()) < 20:
                    st.error(
                        "I could not read this file. "
                        "Please upload a clearer copy."
                    )

                else:
                    state.rows = extract(text)
                    state.text = text

        except Exception as e:
            st.error(
                f"Analysis failed ({type(e).__name__})."
            )

    with st.container():
        st.subheader(
            "Test values (upload a report or type them in)"
        )

        cols = ["test", "value", "unit", "low", "high"]

        edited = st.data_editor(
            [
                {c: str(r.get(c, "")) for c in cols}
                for r in state.get("rows", [])
            ] or [dict.fromkeys(cols, "")],
            num_rows="dynamic"
        )

        rows = [
            {
                **{c: str(r.get(c) or "") for c in cols},
                "result": flag(
                    r.get("value"),
                    r.get("low"),
                    r.get("high")
                )
            }
            for r in edited
            if r.get("test")
        ]

        state.checked = rows

        st.dataframe(rows)

        st.subheader("Patient details")

        with st.form("patient"):
            name = st.text_input(
                "Patient name",
                state.name
            )

            age = st.number_input(
                "Age",
                0,
                120,
                value=0,
                step=1
            )

            weight = st.number_input(
                "Weight (kg)",
                0.0,
                400.0,
                value=0.0
            )

            gender = st.selectbox(
                "Gender (optional)",
                ["Not stated", "Female", "Male", "Other"]
            )

            to = st.text_input("Gmail address").strip()

            auto = st.checkbox(
                "I checked the values and address. Email the report automatically.",
                value=True
            )

            go = st.form_submit_button("Generate report")

        if go:
            if not (
                name
                and age > 0
                and weight > 0
                and rows
                and re.fullmatch(
                    r"[^@\s,]+@[^@\s,]+\.[^@\s,]+",
                    to
                )
            ):
                st.error(
                    "Please enter name, age, weight, a valid email "
                    "and at least one test."
                )

            else:
                patient = {
                    "Name": name,
                    "Age": int(age),
                    "Weight": f"{weight} kg",
                    "Gender": gender,
                    "Email": to
                }

                try:
                    with st.spinner("Writing your report..."):
                        state.pdf = build_pdf(
                            patient,
                            rows,
                            sections(rows)
                        )

                        state.report = (
                            patient,
                            sections(rows)
                        )

                        state.sent_to = (to, name)

                    if auto:
                        email(to, name)

                except Exception as e:
                    st.error(
                        f"Report generation failed ({type(e).__name__})."
                    )

        if "pdf" in state:
            st.subheader("Patient report")

            patient, parts = state.report

            st.table({
                "Detail": list(patient),
                "Value": [str(v) for v in patient.values()]
            })

            for key, value in parts.items():
                st.markdown(
                    f"**{key.replace('_', ' ').title()}**"
                )
                st.text(value)

            st.download_button(
                "⬇️ Download PDF",
                state.pdf,
                "Thyroid-care_AI_Report.pdf",
                "application/pdf"
            )

            if st.button("📧 Send report via Gmail"):
                email(*state.sent_to)

    st.caption(DISCLAIMER)
