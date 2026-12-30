import re
import streamlit as st
import appointments_ui
from documents import extract_text
from local import extract, reply, sections
from mailer import send_report
from report import DISCLAIMER, build_pdf, flag

st.set_page_config(page_title="Thyroid-care AI assistant", page_icon="🩺", layout="wide")
state = st.session_state
state.setdefault("messages", [])
state.setdefault("name", "")

def clear_chat():
    state.messages, state.name = [], ""

def email(to, name):
    try:
        send_report(to, name, state.pdf)
        st.success(f"Report sent to {to}")
    except Exception as e:
        st.error(f"Email was not sent ({type(e).__name__}). Check the address and Gmail secrets.")

st.title("🩺 Thyroid-care AI assistant")
st.caption("Intelligent Thyroid Medical Assistant. Educational information only, not a diagnosis.")
with st.sidebar:
    st.button("🗑️ Clear Chat", on_click=clear_chat, use_container_width=True)
    st.info("No AI API is used. Answers come from built-in rules and documents.")

chat_tab, report_tab, book_tab, admin_tab = st.tabs(["💬 Chat", "📄 Report Analysis", "📅 Book Appointment", "🩺 Doctor Dashboard"])

with chat_tab:
    box = st.container(height=480)
    with box:
        st.chat_message("assistant").write("Welcome to Thyroid-care AI assistant! Say hi, or ask me about your thyroid.")
        for m in state.messages:
            st.chat_message(m["role"]).write(m["content"])
    if text := st.chat_input("Type your message"):
        state.messages.append({"role": "user", "content": text})
        box.chat_message("user").write(text)
        answer, state.name = reply(text, state.name, state.get("checked"))
        state.messages.append({"role": "assistant", "content": answer})
        box.chat_message("assistant").write(answer)

with report_tab:
    file = st.file_uploader("Upload a thyroid report", type=["pdf", "png", "jpg", "jpeg", "docx", "txt", "tif", "tiff", "bmp", "webp"])
    if file and st.button("Analyze report"):
        for key in ("rows", "pdf", "text", "checked"):
            state.pop(key, None)
        try:
            with st.spinner("Reading your report..."):
                text = extract_text(file.name, file.getvalue())[:15000]
                if len(text.strip()) < 20:
                    st.error("I could not read this file. Please upload a clearer copy.")
                else:
                    state.rows, state.text = extract(text), text
        except Exception as e:
            st.error(f"Analysis failed ({type(e).__name__}).")

    if "rows" in state:
        st.subheader("Check these values against your report")
        cols = ["test", "value", "unit", "low", "high"]
        edited = st.data_editor([{c: str(r.get(c, "")) for c in cols} for r in state.rows] or [dict.fromkeys(cols, "")],
                                num_rows="dynamic", use_container_width=True)
        rows = [{**{c: str(r.get(c) or "") for c in cols}, "result": flag(r.get("value"), r.get("low"), r.get("high"))}
                for r in edited if r.get("test")]
        state.checked = rows
        st.dataframe(rows, use_container_width=True)

        with st.form("patient"):
            name = st.text_input("Patient name", state.name)
            age = st.number_input("Age", 0, 120, value=None, step=1)
            weight = st.number_input("Weight (kg)", 0.5, 400.0, value=None)
            gender = st.selectbox("Gender (optional)", ["Not stated", "Female", "Male", "Other"])
            to = st.text_input("Gmail address").strip()
            auto = st.checkbox("I checked the values and address. Email the report automatically.", value=True)
            go = st.form_submit_button("Generate report")
        if go:
            if not (name and age is not None and weight and rows and re.fullmatch(r"[^@\s,]+@[^@\s,]+\.[^@\s,]+", to)):
                st.error("Please enter name, age, weight, a valid email and at least one test.")
            else:
                patient = {"Name": name, "Age": int(age), "Weight": f"{weight} kg", "Gender": gender, "Email": to}
                try:
                    with st.spinner("Writing your report..."):
                        state.pdf = build_pdf(patient, rows, sections(rows))
                        state.sent_to = (to, name)
                    if auto:
                        email(to, name)
                except Exception as e:
                    st.error(f"Report generation failed ({type(e).__name__}).")
        if "pdf" in state:
            st.download_button("⬇️ Download PDF", state.pdf, "Thyroid-care_AI_Report.pdf", "application/pdf")
            if st.button("📧 Send report via Gmail"):
                email(*state.sent_to)
    st.caption(DISCLAIMER)

with book_tab:
    appointments_ui.show("patient")

with admin_tab:
    appointments_ui.show("admin")
