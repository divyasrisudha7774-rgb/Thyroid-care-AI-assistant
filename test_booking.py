import sys, types
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import booking as bk

def test_booking(tmp_path):
    db = bk.connect(f"sqlite:///{tmp_path}/t.db")
    now, day = datetime(2030, 1, 1, 8), date(2030, 1, 2)
    assert len(bk.ALL_SLOTS) == 18 and bk.ALL_SLOTS[-1] == "20:30"
    for bad in ([day] * 3, [day], [date(2029, 1, i) for i in (1, 2, 3)]):
        try: bk.validate_dates(bad, now.date()); raise AssertionError(bad)
        except bk.BookingError: pass

    def attempt(i):
        try: return bk.book(db, day, "09:00", "P", f"p{i}@x.com", "91234567", now)
        except bk.BookingError: return None
    with ThreadPoolExecutor(8) as pool:
        won = [r for r in pool.map(attempt, range(8)) if r]
    assert len(won) == 1 and "09:00" not in bk.free_slots(db, day, now)
    bk.reschedule(db, won[0]["id"], day, "16:00", now)
    assert "09:00" in bk.free_slots(db, day, now)
    bk.cancel(db, won[0]["id"])
    assert "16:00" in bk.free_slots(db, day, now)

def test_app_flow(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setitem(sys.modules, "rag", types.SimpleNamespace(retrieve=lambda q: ""))  # skip the AI model
    at = AppTest.from_file("app.py", default_timeout=60)
    at.secrets["DATABASE_URL"] = f"sqlite:///{tmp_path}/a.db"
    at.secrets["ADMIN_PASSWORD"] = "test-pass"
    at.run()
    for i in range(3):
        at.date_input(key=f"bk_day{i}").set_value(date.today() + timedelta(days=i + 2))
    click = lambda name: next(b for b in at.button if b.label == name).click().run()
    click("Check availability")
    click("Use suggested slot")
    at.text_input(key="bk_name").set_value("Test Person")
    at.text_input(key="bk_email").set_value("t@example.com")
    at.text_input(key="bk_phone").set_value("91234567")
    click("Review appointment")
    assert "bk_done" not in at.session_state
    click("Confirm Booking")
    assert at.session_state["bk_done"]["status"] == "Confirmed"
    at.text_input(key="adm_pw").set_value("test-pass").run()
    at.checkbox(key="adm_sure_" + at.session_state["bk_done"]["id"]).check().run()
    click("Cancel appointment")
    assert not at.exception
    assert bk.appointments(bk.connect(at.secrets["DATABASE_URL"]))[0]["status"] == "Cancelled"
