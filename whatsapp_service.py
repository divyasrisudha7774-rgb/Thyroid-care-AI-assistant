"""WhatsApp Business Cloud API template messages, sent at most once each. No Streamlit here."""
import logging
import os
import requests
from sqlalchemy import insert, update
from sqlalchemy.exc import IntegrityError
import booking as bk

log = logging.getLogger(__name__)
TEMPLATES = {"confirmed": "appointment_confirmed", "reminder": "appointment_reminder",
             "cancelled": "appointment_cancelled", "rescheduled": "appointment_rescheduled"}
NOT_CONFIGURED = "WhatsApp is not configured, so no message was sent. The appointment change is saved."

def configured(get=os.environ.get):
    return bool(get("WHATSAPP_ACCESS_TOKEN") and get("WHATSAPP_PHONE_NUMBER_ID"))

def _claim(engine, key):
    """The primary key lets only one process send a given message; failed ones can be retried."""
    n = bk.notifications
    try:
        with engine.begin() as c:
            c.execute(insert(n).values(key=key, status="sending"))
        return True
    except IntegrityError:
        with engine.begin() as c:
            return c.execute(update(n).where(n.c.key == key, n.c.status == "failed")
                             .values(status="sending")).rowcount == 1

def _post(to, template, values, get):
    """Returns "sent", "failed" (safe to retry) or "unknown" (may have arrived, never retried)."""
    url = (f"https://graph.facebook.com/{get('WHATSAPP_API_VERSION') or 'v26.0'}/"
           f"{get('WHATSAPP_PHONE_NUMBER_ID')}/messages")
    body = {"messaging_product": "whatsapp", "to": to, "type": "template",
            "template": {"name": template, "language": {"code": get("WHATSAPP_LANGUAGE") or "en"},
                         "components": [{"type": "body", "parameters": [{"type": "text", "text": v} for v in values]}]}}
    try:
        r = requests.post(url, json=body, timeout=10,
                          headers={"Authorization": f"Bearer {get('WHATSAPP_ACCESS_TOKEN')}"})
    except requests.ConnectTimeout:
        return "failed"
    except requests.RequestException as e:
        log.warning("WhatsApp request unclear: %s", type(e).__name__)
        return "unknown"
    if r.ok:
        return "sent"
    try:
        code = r.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        code = None
    log.warning("WhatsApp rejected a message: HTTP %s, code %s", r.status_code, code)
    return "failed" if r.status_code < 500 else "unknown"

def notify(engine, appt, event, get=os.environ.get):
    """Send to the patient (with consent) and the admin. Never raises; returns {audience: result}."""
    if not configured(get):
        return {}
    results = {}
    try:
        values = [" ".join(appt["name"].split()), appt["token"], appt["day"], bk.label(appt["time"]),
                  str(get("CLINIC_NAME") or "Thyroid Care Clinic"),
                  {"cancelled": "Cancelled", "rescheduled": "Rescheduled"}.get(event, "Confirmed")]
        people = {"patient": bk.phone_digits(appt["phone"]) if appt["consent"] else "",
                  "admin": bk.phone_digits(str(get("WHATSAPP_ADMIN_NUMBER") or ""))}
        if event == "reminder":
            del people["admin"]
        for who, to in people.items():
            if not to:
                continue
            key = f"{appt['id']}:{event}:{appt['version']}:{who}"
            if not _claim(engine, key):
                results[who] = "duplicate"
                continue
            template = get(f"WHATSAPP_TEMPLATE_{event.upper()}") or TEMPLATES[event]
            results[who] = _post(to, template, values, get)
            with engine.begin() as c:
                c.execute(update(bk.notifications).where(bk.notifications.c.key == key)
                          .values(status=results[who]))
    except Exception as e:
        log.warning("WhatsApp notification error: %s", type(e).__name__)
        results["error"] = "failed"
    return results

def describe(results, get=os.environ.get):
    if not configured(get):
        return NOT_CONFIGURED
    if not results:
        return "No WhatsApp message was due (no patient consent or admin number)."
    return "WhatsApp: " + ", ".join(f"{who} {result}" for who, result in results.items()) + "."
