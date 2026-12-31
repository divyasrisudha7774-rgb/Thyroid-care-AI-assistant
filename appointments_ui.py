"""Streamlit screens for patient booking and the doctor dashboard."""
import hmac
import os
import re
from datetime import date, timedelta
import streamlit as st
import booking as bk
import whatsapp_service as wa

state = st.session_state

def setting(key, default=""):
    try:
        return st.secrets.get(key) or os.environ.get(key, default)
    except FileNotFoundError:
        return os.environ.get(key, default)

@st.cache_resource
def database(url):
    return bk.connect(url)

def engine():
    return database(setting("DATABASE_URL") or "sqlite:///appointments.db")

def current():
    return bk.now(setting("TIMEZONE", "Asia/Singapore"))

def nice(day):
    return f"{date.fromisoformat(str(day)):%a %d %b %Y}"

def pick(slot):
    state.bk_slot = slot
    state.pop("bk_review", None)

def reset():
    for key in ("bk_dates", "bk_slot", "bk_review", "bk_done", "bk_error", "bk_wa"):
        state.pop(key, None)

def confirm():
    r = state.bk_review
    try:
        state.bk_done = bk.book(engine(), current=current(), **r)
        state.bk_wa = wa.describe(wa.notify(engine(), state.bk_done, "confirmed", setting), setting)
    except bk.BookingError as e:
        state.bk_error = str(e)
        state.pop("bk_slot", None)
    except Exception as e:
        state.bk_error = f"Booking could not be saved ({type(e).__name__}). Please try again."
    state.pop("bk_review", None)

def summary(a):
    with st.container(border=True):
        st.text(f"Patient: {a['name']}\nEmail: {a['email']}\nPhone: {a['phone']}\n"
                f"Date: {nice(a['day'])}\nTime: {bk.label(a['time'])}")

def patient_page():
    st.subheader("Book a 30-minute consultation")
    st.caption("Open 9:00 AM – 1:00 PM and 4:00 PM – 9:00 PM. For emergencies, call your local emergency number.")
    if not setting("DATABASE_URL"):
        st.warning("Test storage: bookings are saved in a local file and can be lost when a cloud app restarts.")
    if "bk_done" in state:
        a = state.bk_done
        st.success(f"Appointment confirmed. Your appointment ID is **{a['id']}**. Please save it.")
        st.metric("Your token number", a["token"])
        st.info(state.get("bk_wa", ""))
        summary(a)
        st.button("Book another appointment", on_click=reset)
        return
    today = current().date()
    st.write("**1. Your preferred dates**, most preferred first (3 required, up to 5)")
    days = [col.date_input(f"Choice {i + 1}" + (" (optional)" if i > 2 else ""), value=None, min_value=today,
                           max_value=today + timedelta(days=365), key=f"bk_day{i}", on_change=reset)
            for i, col in enumerate(st.columns(5))]
    if st.button("Check availability", type="primary"):
        reset()
        try:
            state.bk_dates = bk.validate_dates(days, today)
        except bk.BookingError as e:
            st.error(str(e))
    if "bk_error" in state:
        st.error(state.bk_error)
    if "bk_dates" not in state:
        return

    free = {d: bk.free_slots(engine(), d, current()) for d in state.bk_dates}
    for i, (d, slots) in enumerate(free.items(), 1):
        am = len([t for t in slots if t in bk.SLOTS["Morning"]])
        st.write(f"Choice {i}, {nice(d)}: {am} morning and {len(slots) - am} evening slots free")
    best = next((d for d in free if free[d]), None)
    if best is None:
        st.info("All your dates are full. Change the dates above and check again.")
        return
    st.success(f"Suggested: {nice(best)}, {bk.label(free[best][0])} (earliest slot on your highest-ranked open date)")
    st.button("Use suggested slot", on_click=pick, args=((best, free[best][0]),))

    st.write("**2. Choose a slot**")
    day = st.selectbox("Date", [d for d in free if free[d]], format_func=nice, key="bk_view")
    for session, times in bk.SLOTS.items():
        st.markdown(f"**{session}**")
        open_times = [t for t in times if t in free[day]]
        if not open_times:
            st.caption("No free slots in this session.")
        cols = st.columns(4)
        for i, t in enumerate(open_times):
            cols[i % 4].button(bk.label(t), key=f"bk_{day}_{t}", on_click=pick, args=((day, t),),
                               type="primary" if state.get("bk_slot") == (day, t) else "secondary")
    if "bk_slot" not in state:
        return
    day, time = state.bk_slot
    if time not in free.get(day, []):
        state.pop("bk_slot")
        st.warning("Your selected slot was just taken. Please choose another.")
        return

    st.write(f"**3. Your details** for {nice(day)}, {bk.label(time)}")
    with st.form("bk_details"):
        name = st.text_input("Full name", key="bk_name", max_chars=100).strip()
        mail = st.text_input("Email", key="bk_email", max_chars=254).strip()
        phone = st.text_input("Phone number", key="bk_phone", max_chars=20).strip()
        consent = st.checkbox("Send me appointment updates on WhatsApp at this number", key="bk_consent")
        st.caption("Include your country code. An 8-digit number is treated as Singapore (+65).")
        if st.form_submit_button("Review appointment"):
            digits = re.sub(r"[\s()+-]", "", phone)
            if name and re.fullmatch(r"[^@\s,]+@[^@\s,]+\.[^@\s,]+", mail) and re.fullmatch(r"\d{7,15}", digits):
                state.bk_review = dict(day=day, time=time, name=name, email=mail, phone=phone, consent=consent)
            else:
                state.pop("bk_review", None)
                st.error("Enter your name, a valid email and a phone number with 7 to 15 digits.")
    if "bk_review" in state:
        st.write("**4. Check and confirm.** Nothing is booked until you press Confirm Booking.")
        summary(state.bk_review)
        st.button("Confirm Booking", type="primary", on_click=confirm)

def act(fn, appt_id, *args, event=None):
    try:
        fn(engine(), appt_id, *args)
        msg = "Appointment updated."
        if event:
            msg += " " + wa.describe(wa.notify(engine(), bk.get(engine(), appt_id), event, setting), setting)
        state.adm_msg = (True, msg)
    except bk.BookingError as e:
        state.adm_msg = (False, str(e))
    except Exception as e:
        state.adm_msg = (False, f"Update failed ({type(e).__name__}).")

def look_up():
    state.live_key = (state.live_token, state.live_phone)

@st.fragment(run_every=30)
def live_result():
    mine = bk.find_own(engine(), *state.live_key)
    if not mine:
        st.error("No appointment matches that token and phone number.")
        return
    v = bk.live_view(bk.appointments(engine()), mine, current())
    for col, (title, value) in zip(st.columns(3), [("Your token", v["token"]), ("Now serving", v["serving"]),
                                                   ("Patients waiting today", v["waiting"])]):
        col.metric(title, value)
    ahead = "" if v["ahead"] is None else f" Ahead of you: {v['ahead']}."
    st.info(f"Status: {v['status']}. {v['note']}.{ahead}")
    st.caption(f"Updates every 30 seconds. Last checked {current():%I:%M %p} Singapore time.")

def live_page():
    st.subheader("Live token status")
    with st.form("live"):
        st.text_input("Token number", key="live_token", placeholder="THY001")
        st.text_input("Phone number used for booking", key="live_phone")
        st.form_submit_button("Check status", on_click=look_up)
    if "live_key" in state:
        live_result()

def today_panel(rows):
    today = current().date()
    todays = [r for r in rows if r["day"] == today.isoformat()]
    serving = next((r for r in todays if r["queue"] == "In Progress" and r["status"] == "Confirmed"), None)
    st.write(f"**Today's appointments, {nice(today)}**")
    a, b = st.columns(2)
    a.metric("Now serving", serving["token"] if serving else "None")
    b.metric("Patients waiting", sum(r["status"] == "Confirmed" and not r["queue"] for r in todays))
    query = st.text_input("Search all appointments by patient name or token", key="adm_search").strip().casefold()
    found = [r for r in rows if query in r["name"].casefold() or query in (r["token"] or "").casefold()]
    shown = found if query else todays
    st.dataframe([{"Token": r["token"], "Patient": r["name"], "Phone": r["phone"], "Email": r["email"],
                   "Date": r["day"], "Time": bk.label(r["time"]), "Status": bk.queue_status(r, today)}
                  for r in shown], hide_index=True)
    open_ = {r["id"]: r for r in todays if r["status"] == "Confirmed" and r["queue"] != "Completed"}
    if not open_:
        return
    chosen = st.selectbox("Update queue for", list(open_), key="adm_queue",
                          format_func=lambda i: f"{open_[i]['token']}, {open_[i]['name']}, {open_[i]['time']}")
    busy = open_[chosen]["queue"] == "In Progress"
    x, y, z = st.columns(3)
    x.button("Mark In Progress", disabled=busy, on_click=act, args=(bk.set_queue, chosen, "In Progress", today))
    y.button("Mark Completed", disabled=not busy, on_click=act, args=(bk.set_queue, chosen, "Completed", today))
    z.button("Return to waiting", disabled=not busy, on_click=act, args=(bk.set_queue, chosen, None, today))

def logout():
    state.adm_ok, state.adm_pw = False, ""

def admin_page():
    st.subheader("Doctor appointment dashboard")
    password = str(setting("ADMIN_PASSWORD"))
    if not password:
        st.info("Set ADMIN_PASSWORD in your Streamlit secrets to enable the dashboard.")
        return
    if not state.get("adm_ok"):
        entered = st.text_input("Admin password", type="password", key="adm_pw")
        if not hmac.compare_digest(entered.encode(), password.encode()):
            if entered:
                st.error("Wrong password.")
            return
        state.adm_ok = True
    st.button("Log out", on_click=logout)
    if "adm_msg" in state:
        ok, msg = state.pop("adm_msg")
        (st.success if ok else st.error)(msg)
    if not wa.configured(setting):
        st.info(wa.NOT_CONFIGURED.split(",")[0] + ". Add the credentials to your secrets to enable messages.")
    st.button("Refresh")
    rows = bk.appointments(engine())
    today_panel(rows)
    view = lambda r: {"Token": r["token"], "Patient": r["name"], "Appointment ID": r["id"], "Date": r["day"], "Time": bk.label(r["time"]),
                      "Email": r["email"], "Phone": r["phone"], "Status": r["status"]}

    day = st.date_input("Daily schedule for", current().date(), key="adm_day")
    booked = {r["time"]: r for r in rows if r["day"] == day.isoformat() and r["status"] == "Confirmed"}
    st.dataframe([{"Session": s, "Time": bk.label(t), "Patient": booked.get(t, {}).get("name", "Free"),
                   "Token": booked.get(t, {}).get("token", ""),
                   "Appointment ID": booked.get(t, {}).get("id", "")} for s, ts in bk.SLOTS.items() for t in ts],
                 hide_index=True)
    st.write("**All appointments**")
    status = st.radio("Show", ["All", "Confirmed", "Cancelled"], horizontal=True, key="adm_filter")
    st.dataframe([view(r) for r in rows if status in ("All", r["status"])], hide_index=True)

    active = {r["id"]: r for r in rows if r["status"] == "Confirmed" and not r["queue"]}
    if not active:
        st.caption("No active appointments to cancel or reschedule.")
        return
    st.write("**Cancel or reschedule**")
    chosen = st.selectbox("Appointment", list(active), key="adm_id",
                          format_func=lambda i: f"{active[i]['day']} {active[i]['time']}, {active[i]['name']}, {active[i]['token']} ({i})")
    today = current().date()
    new_day = st.date_input("New date", today, min_value=today, key="adm_new_day")
    slots = bk.free_slots(engine(), new_day, current())
    new_time = st.selectbox("New time", slots, format_func=bk.label, key="adm_new_time")
    st.button("Reschedule", disabled=not slots, on_click=act, args=(bk.reschedule, chosen, new_day, new_time, current()),
              kwargs={"event": "rescheduled"})
    sure = st.checkbox("Yes, cancel this appointment", key=f"adm_sure_{chosen}")
    st.button("Cancel appointment", disabled=not sure, on_click=act, args=(bk.cancel, chosen), kwargs={"event": "cancelled"})

def show(page):
    """A database problem is shown inside its tab and leaves chat and reports working."""
    try:
        {"admin": admin_page, "live": live_page, "patient": patient_page}[page]()
    except Exception as e:
        st.error(f"Appointments are unavailable ({type(e).__name__}). Check DATABASE_URL.")
