# Setup, migration and testing

## Database migration
Back up the database, then deploy. On first start the app creates `appointment_tokens` and
`notifications` and gives tokens to existing confirmed appointments. `appointments` is not altered.
Old appointments have no WhatsApp consent, so they get no patient messages. To roll back, deploy the old code;
the new tables can stay. Do not drop `appointment_tokens`, or numbering restarts.

## WhatsApp Cloud API
1. At developers.facebook.com, create an app with the WhatsApp use case and link a Meta business portfolio.
2. In the app's WhatsApp API setup page, note the **Phone number ID**. With the test number, add the
   patient and admin test phones to the allowed recipient list (error 131030 means one is missing).
3. For production, register your own business number, add a payment method, and create a system user
   with a permanent token (`whatsapp_business_messaging`, `whatsapp_business_management`).
   The temporary token on the setup page expires within a day.
4. In WhatsApp Manager, create four **Utility** templates, language English (`en`):
   `appointment_confirmed`, `appointment_reminder`, `appointment_cancelled`, `appointment_rescheduled`.
   If you pick English (US), set `WHATSAPP_LANGUAGE` to `en_US`. Use this body in each, changing the first line:

       Appointment confirmation.
       Patient: {{1}}
       Token: {{2}}
       Date: {{3}}
       Time: {{4}}
       Clinic: {{5}}
       Status: {{6}}
       Please contact the clinic if you need help.

   Sample values: Test Patient, THY001, 2030-01-02, 09:00 AM – 09:30 AM, Your Clinic, Confirmed.
   Wait for approval before testing.
5. Add the values from `.streamlit/secrets.toml.example` to Streamlit Cloud: app Settings, Secrets.

"sent" means Meta accepted the message, not that it was delivered (delivery status needs a webhook, not included).
Follow Meta's Business Messaging Policy; health-related messaging has restrictions, so review it before launch.
Patients who ask to stop must be removed (set `consent` to false in `appointment_tokens`).

## Reminders
In GitHub: Settings, Secrets and variables, Actions. Add the secrets named in
`.github/workflows/reminders.yml`, then run the workflow once from the Actions tab.
It needs hosted PostgreSQL (the same `DATABASE_URL` as the app). Runs can be late. GitHub can disable
schedules in inactive public repositories. Reminders go out within 24 hours of the slot (`REMINDER_HOURS`),
and not within 2 hours of booking or rescheduling.

## Automated tests
    pip install -r requirements.txt pytest
    pytest -q
Set `TEST_DATABASE_URL` to an empty, disposable PostgreSQL database to include that test.

## Manual tests (made-up data, your own test phones)
1. Without WhatsApp secrets, book: you get a token and a "not configured" notice.
2. With secrets and consent ticked, book: patient and admin both receive the confirmation.
3. Book two more: tokens increase. Two browsers confirming one slot: only one succeeds.
4. Live Token tab: enter token and phone. A wrong phone shows nothing.
5. Dashboard: mark In Progress, check the live tab, mark Completed. Search by name and token.
6. Reschedule: same token, one rescheduled message. Cancel: one cancelled message; the next booking gets a new number.
7. Book a slot 3 to 24 hours ahead, wait over 2 hours, run the workflow twice: one reminder only.
