import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import pytest
import booking as bk
import whatsapp_service as wa
import send_reminders

NOW, DAY = datetime(2030, 1, 2, 8), date(2030, 1, 2)
CONF = {"WHATSAPP_ACCESS_TOKEN": "x", "WHATSAPP_PHONE_NUMBER_ID": "1", "WHATSAPP_ADMIN_NUMBER": "6500000000"}

@pytest.fixture
def db(tmp_path):
    return bk.connect(f"sqlite:///{tmp_path}/t.db")

def make(db, i, time=None, day=DAY, consent=True):
    return bk.book(db, day, time or bk.ALL_SLOTS[i], f"P{i}", f"{uuid.uuid4().hex}@x.com", "91234567", NOW, consent)

def test_tokens_unique_under_concurrency_and_never_reused(db):
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda i: make(db, i)["token"], range(12)))
    assert len(set(got)) == 12 and "THY001" in got
    last = next(r for r in bk.appointments(db) if r["token"] == max(got))
    bk.cancel(db, last["id"])
    assert make(db, 0, last["time"])["token"] > max(got)

def test_queue_workflow(db):
    late, early = make(db, 0, "10:00"), make(db, 1, "09:00")
    bk.set_queue(db, early["id"], "In Progress", DAY)
    with pytest.raises(bk.BookingError):
        bk.set_queue(db, late["id"], "In Progress", DAY)
    with pytest.raises(bk.BookingError):
        bk.cancel(db, early["id"])
    view = bk.live_view(bk.appointments(db), bk.get(db, late["id"]), NOW)
    assert (view["serving"], view["ahead"], view["status"]) == (early["token"], 1, "Waiting")
    bk.set_queue(db, early["id"], "Completed", DAY)
    bk.set_queue(db, late["id"], "In Progress", DAY)
    assert bk.find_own(db, late["token"].lower(), "+65 9123 4567")["id"] == late["id"]
    assert bk.find_own(db, late["token"], "80000000") is None

def test_reschedule_keeps_token(db):
    a = make(db, 0)
    bk.reschedule(db, a["id"], DAY, "16:00", NOW)
    moved = bk.get(db, a["id"])
    assert (moved["token"], moved["version"]) == (a["token"], 1)

def test_old_appointments_get_tokens(db, tmp_path):
    a = make(db, 0)
    with db.begin() as c:
        c.execute(bk.tokens.delete())
    again = bk.connect(f"sqlite:///{tmp_path}/t.db")
    assert bk.get(again, a["id"])["token"] > a["token"] and not bk.get(again, a["id"])["consent"]

def test_notifications_once_and_retry(db, monkeypatch):
    sent, outcome = [], ["failed"]
    monkeypatch.setattr(wa, "_post", lambda to, *a: (sent.append(to), outcome[0])[1])
    a = make(db, 2)
    assert wa.notify(db, a, "confirmed", {}.get) == {} and not sent
    assert wa.notify(db, a, "confirmed", CONF.get) == {"patient": "failed", "admin": "failed"}
    outcome[0] = "sent"
    assert wa.notify(db, a, "confirmed", CONF.get)["patient"] == "sent"
    assert wa.notify(db, a, "confirmed", CONF.get)["patient"] == "duplicate"
    assert sent[:2] == ["6591234567", "6500000000"] and len(sent) == 4

def test_reminders(db, monkeypatch):
    sent = []
    monkeypatch.setattr(wa, "_post", lambda *a: (sent.append(a), "sent")[1])
    make(db, 0, "09:00"), make(db, 1, "09:30", consent=False), make(db, 2, "10:00", DAY + timedelta(days=3))
    later = NOW + timedelta(minutes=10)
    assert send_reminders.run(db, later, CONF.get) == {}  # just booked
    later = datetime(2030, 1, 1, 12)
    with db.begin() as c:
        c.execute(bk.tokens.update().values(changed_at=later - timedelta(days=1)))
    assert send_reminders.run(db, later, CONF.get) == {"sent": 1}
    assert send_reminders.run(db, later, CONF.get) == {"duplicate": 1} and len(sent) == 1

def test_payload_and_failures(monkeypatch):
    seen = {}
    class Reply:
        ok, status_code = False, 400
        def json(self):
            return {"error": {"code": 131030}}
    monkeypatch.setattr(wa.requests, "post", lambda url, **kw: (seen.update(kw, url=url), Reply())[1])
    assert wa._post("65", "t", ["a"] * 6, CONF.get) == "failed"
    assert seen["url"].endswith("/v26.0/1/messages") and seen["json"]["type"] == "template"

@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="set TEST_DATABASE_URL to an empty database")
def test_postgres_concurrency():
    pg = bk.connect(os.environ["TEST_DATABASE_URL"])
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda i: make(pg, i)["token"], range(12)))
    assert len(set(got)) == 12

def test_manual_report_without_upload(monkeypatch):
    import sys, types
    from streamlit.testing.v1 import AppTest
    monkeypatch.setitem(sys.modules, "rag", types.SimpleNamespace(retrieve=lambda q: ""))
    at = AppTest.from_file("app.py", default_timeout=60)
    at.session_state["rows"] = [{"test": "TSH", "value": "8", "unit": "mIU/L", "low": "0.4", "high": "4"}]
    at.run()  # no file uploaded; the table and patient form must still be there
    next(t for t in at.text_input if t.label == "Patient name").set_value("Test Person")
    next(t for t in at.text_input if t.label == "Gmail address").set_value("t@example.com")
    at.number_input[0].set_value(40)
    at.number_input[1].set_value(60.0)
    at.checkbox[0].uncheck()
    next(b for b in at.button if b.label == "Generate report").click().run()
    assert not at.exception and not at.error
    assert "Thyroid Summary Report" in [h.value for h in at.header]
    assert at.session_state["pdf"].startswith(b"%PDF") and len(at.table) == 2
