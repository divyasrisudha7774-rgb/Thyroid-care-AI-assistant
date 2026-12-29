import smtplib
from email.message import EmailMessage
import streamlit as st

def send_report(to, name, pdf):
    msg = EmailMessage()
    msg["Subject"] = "Your Thyroid-care AI assistant Thyroid Summary Report"
    msg["From"], msg["To"] = st.secrets["GMAIL_ADDRESS"], to
    msg.set_content(f"Dear {name},\n\nPlease find attached your thyroid summary report. It is for education "
                    "only, so please discuss it with a qualified doctor.\n\nKind regards,\nThyroid-care AI assistant")
    msg.add_attachment(pdf, maintype="application", subtype="pdf", filename="Thyroid-care_AI_Report.pdf")
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(st.secrets["GMAIL_ADDRESS"], st.secrets["GMAIL_APP_PASSWORD"])
        server.send_message(msg)
