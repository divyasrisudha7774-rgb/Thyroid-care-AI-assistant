"""Run on a schedule (GitHub Actions or cron). Prints counts only, never patient data."""
import os
from collections import Counter
from datetime import datetime, timedelta
import booking as bk
import whatsapp_service as wa

def run(engine, current, get=os.environ.get):
    ahead = timedelta(hours=float(get("REMINDER_HOURS") or 24))
    count = Counter()
    for a in bk.appointments(engine):
        start = datetime.fromisoformat(f"{a['day']}T{a['time']}")
        just_changed = a["changed_at"] and current - a["changed_at"] < timedelta(hours=2)
        if (a["status"] == "Confirmed" and not a["queue"] and a["consent"] and not just_changed
                and current < start <= current + ahead):
            fresh = bk.get(engine, a["id"])  # it may have been cancelled or moved meanwhile
            if fresh["status"] == "Confirmed" and fresh["version"] == a["version"]:
                count.update(wa.notify(engine, fresh, "reminder", get).values())
    return dict(count)

if __name__ == "__main__":
    if not os.environ.get("DATABASE_URL") or not wa.configured():
        print("Reminders skipped: set DATABASE_URL and the WhatsApp variables.")
    else:
        result = run(bk.connect(os.environ["DATABASE_URL"]), bk.now(os.environ.get("TIMEZONE") or "Asia/Singapore"))
        print("Reminder results:", result)
        if result.get("failed"):
            raise SystemExit(1)
