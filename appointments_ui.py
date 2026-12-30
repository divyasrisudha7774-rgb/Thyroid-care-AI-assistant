"""Streamlit screens for patient booking and the doctor dashboard."""
import hmac
import re
from datetime import date, timedelta
import streamlit as st
import booking as bk

state = st.session_state

def setting(key, default=""):
    try:
        return st.secrets.get(key, default)
    except FileNotFoundError:
        return default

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
    for key in ("bk_dates", "bk_slot", "bk_review", "bk_done", "bk_error"):
        state.pop(key, None)

def confirm():
    r = state.bk_review
    try:
        state.bk_done = bk.book(engine(), current=current(), **r)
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
        if st.form_submit_button("Review appointment"):
            digits = re.sub(r"[\s()+-]", "", phone)
            if name and re.fullmatch(r"[^@\s,]+@[^@\s,]+\.[^@\s,]+", mail) and re.fullmatch(r"\d{7,15}", digits):
                state.bk_review = dict(day=day, time=time, name=name, email=mail, phone=phone)
            else:
                state.pop("bk_review", None)
                st.error("Enter your name, a valid email and a phone number with 7 to 15 digits.")
    if "bk_review" in state:
        st.write("**4. Check and confirm.** Nothing is booked until you press Confirm Booking.")
        summary(state.bk_review)
        st.button("Confirm Booking", type="primary", on_click=confirm)

def act(fn, *args):
    try:
        fn(engine(), *args)
        state.adm_msg = (True, "Appointment updated.")
    except bk.BookingError as e:
        state.adm_msg = (False, str(e))
    except Exception as e:
        state.adm_msg = (False, f"Update failed ({type(e).__name__}).")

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
    rows = bk.appointments(engine())
    view = lambda r: {"Patient": r["name"], "Appointment ID": r["id"], "Date": r["day"], "Time": bk.label(r["time"]),
                      "Email": r["email"], "Phone": r["phone"], "Status": r["status"]}

    day = st.date_input("Daily schedule for", current().date(), key="adm_day")
    booked = {r["time"]: r for r in rows if r["day"] == day.isoformat() and r["status"] == "Confirmed"}
    st.dataframe([{"Session": s, "Time": bk.label(t), "Patient": booked.get(t, {}).get("name", "Free"),
                   "Appointment ID": booked.get(t, {}).get("id", "")} for s, ts in bk.SLOTS.items() for t in ts],
                 hide_index=True)
    st.write("**All appointments**")
    status = st.radio("Show", ["All", "Confirmed", "Cancelled"], horizontal=True, key="adm_filter")
    st.dataframe([view(r) for r in rows if status in ("All", r["status"])], hide_index=True)

    active = {r["id"]: r for r in rows if r["status"] == "Confirmed"}
    if not active:
        st.caption("No active appointments to cancel or reschedule.")
        return
    st.write("**Cancel or reschedule**")
    chosen = st.selectbox("Appointment", list(active), key="adm_id",
                          format_func=lambda i: f"{active[i]['day']} {active[i]['time']}, {active[i]['name']} ({i})")
    today = current().date()
    new_day = st.date_input("New date", today, min_value=today, key="adm_new_day")
    slots = bk.free_slots(engine(), new_day, current())
    new_time = st.selectbox("New time", slots, format_func=bk.label, key="adm_new_time")
    st.button("Reschedule", disabled=not slots, on_click=act, args=(bk.reschedule, chosen, new_day, new_time, current()))
    sure = st.checkbox("Yes, cancel this appointment", key=f"adm_sure_{chosen}")
    st.button("Cancel appointment", disabled=not sure, on_click=act, args=(bk.cancel, chosen))

def show(page):
    """A database problem is shown inside its tab and leaves chat and reports working."""
    try:
        (admin_page if page == "admin" else patient_page)()
    except Exception as e:
        st.error(f"Appointments are unavailable ({type(e).__name__}). Check DATABASE_URL.")
