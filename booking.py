"""Appointment rules and storage. No Streamlit here, so it can be tested alone."""
import secrets
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import Column, Index, MetaData, String, Table, create_engine, insert, select, text, update
from sqlalchemy.exc import IntegrityError

SESSIONS = {"Morning": (9, 13), "Evening": (16, 21)}
SLOTS = {name: [f"{h:02d}:{m:02d}" for h in range(a, b) for m in (0, 30)] for name, (a, b) in SESSIONS.items()}
ALL_SLOTS = [t for times in SLOTS.values() for t in times]

meta = MetaData()
table = Table("appointments", meta,
              Column("id", String(24), primary_key=True), Column("day", String(10), nullable=False),
              Column("time", String(5), nullable=False), Column("name", String(100), nullable=False),
              Column("email", String(254), nullable=False), Column("phone", String(20), nullable=False),
              Column("status", String(10), nullable=False))
live = text("status = 'Confirmed'")
# The database itself enforces these, so two simultaneous bookings cannot both succeed.
# Cancelled rows are ignored, which frees their slots.
Index("one_booking_per_slot", table.c.day, table.c.time, unique=True, sqlite_where=live, postgresql_where=live)
Index("one_booking_per_email_per_day", table.c.day, table.c.email, unique=True, sqlite_where=live, postgresql_where=live)

class BookingError(Exception):
    pass

def connect(url):
    args = {}
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    if url.startswith("postgresql"):
        args = {"prepare_threshold": None, "connect_timeout": 10}  # works with connection poolers
    engine = create_engine(url, connect_args=args, pool_pre_ping=True)
    meta.create_all(engine)
    if engine.dialect.name == "postgresql":  # block public REST access on hosts such as Supabase
        with engine.begin() as c:
            c.execute(text("ALTER TABLE appointments ENABLE ROW LEVEL SECURITY"))
    return engine

def now(tz):
    return datetime.now(ZoneInfo(tz)).replace(tzinfo=None)

def validate_dates(days, today):
    days = [d for d in days if d]
    if not 3 <= len(days) <= 5:
        raise BookingError("Choose between 3 and 5 preferred dates.")
    if len(set(days)) != len(days):
        raise BookingError("Each preferred date must be different.")
    if any(d < today or d > today + timedelta(days=365) for d in days):
        raise BookingError("Dates must be from today up to one year ahead.")
    return days

def free_slots(engine, day, current):
    with engine.connect() as c:
        taken = set(c.scalars(select(table.c.time).where(table.c.day == day.isoformat(), live)))
    return [t for t in ALL_SLOTS if t not in taken and datetime.fromisoformat(f"{day}T{t}") > current]

def _check(engine, day, time, current):
    if time not in free_slots(engine, day, current):
        raise BookingError("That slot is no longer available. Please choose another.")

def book(engine, day, time, name, email, phone, current):
    _check(engine, day, time, current)
    row = dict(id=f"APT-{day:%Y%m%d}-{secrets.token_hex(4).upper()}", day=day.isoformat(), time=time,
               name=name.strip(), email=email.strip().lower(), phone=phone.strip(), status="Confirmed")
    try:
        with engine.begin() as c:
            c.execute(insert(table).values(**row))
    except IntegrityError:
        raise BookingError("Not booked: the slot was just taken, or this email already has an appointment that day.")
    return row

def _change(engine, appt_id, **values):
    with engine.begin() as c:
        done = c.execute(update(table).where(table.c.id == appt_id, live).values(**values)).rowcount
    if not done:
        raise BookingError("This appointment is not active any more.")

def cancel(engine, appt_id):
    _change(engine, appt_id, status="Cancelled")

def reschedule(engine, appt_id, day, time, current):
    _check(engine, day, time, current)
    try:
        _change(engine, appt_id, day=day.isoformat(), time=time)
    except IntegrityError:
        raise BookingError("Not moved: the slot was just taken, or the patient already has a booking that day.")

def appointments(engine):
    with engine.connect() as c:
        return [dict(r) for r in c.execute(select(table).order_by(table.c.day, table.c.time)).mappings()]

def label(time):
    start = datetime.strptime(time, "%H:%M")
    return f"{start:%I:%M %p} – {start + timedelta(minutes=30):%I:%M %p}"
