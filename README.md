# Thyroid-care AI assistant
Thyroid information chatbot with report analysis, PDF reports, Gmail delivery and Clear Chat.

## Run locally
1. Install Python 3.12 and Tesseract OCR.
2. `pip install -r requirements.txt`
3. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` and fill it in.
4. `streamlit run app.py`

## Gmail App Password
Turn on 2-Step Verification in your Google Account, then create an App Password. Use it, not your normal password.

## GitHub
Create a repository, then in this folder:

    git init
    git add .
    git commit -m "Thyroid-care AI assistant"
    git branch -M main
    git remote add origin https://github.com/YOUR_NAME/thyroid-care-ai-assistant.git
    git push -u origin main

## Streamlit Community Cloud
1. Go to share.streamlit.io and sign in with GitHub.
2. Create an app, choose the repository, branch `main`, file `app.py`.
3. In Advanced settings choose Python 3.12 and paste your secrets.
4. Deploy. The first build takes several minutes.

## Notes
- Add trusted guideline files (PDF, DOCX, TXT) to `knowledge/`. The included text is a short starter summary, not an official guideline; have a clinician review it.
- No AI API: chat answers come from `knowledge/`, and report explanations follow fixed rules.
- Legacy .doc files are not supported.
- Anyone with the app link can send email from your Gmail. Keep the app private or add a login before sharing.
- Use hosted PostgreSQL in production; a local SQLite file on Community Cloud can be lost.
- This is a prototype, not a certified medical device. Test with made-up reports first.

## Tokens, live queue and WhatsApp
Each booking gets a token (THY001 onwards, never reused), shown on the confirmation screen and dashboard.
See `WHATSAPP_SETUP.md` for database migration, WhatsApp setup, reminders and testing.
