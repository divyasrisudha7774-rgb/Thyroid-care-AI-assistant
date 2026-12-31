"""Appointment rules and storage. No Streamlit here, so it can be tested alone."""
import secrets
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import (Boolean, Column, DateTime, Index, Integer, MetaData, String, Table, create_engine,
                        insert, select, text, update)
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

# New tables only, so the existing appointments table is never altered.
# AUTOINCREMENT (SQLite) and SERIAL (PostgreSQL) never hand out a number twice.
tokens = Table("appointment_tokens", meta,
               Column("number", Integer, primary_key=True, autoincrement=True),
               Column("appt_id", String(24), nullable=False, unique=True),
               Column("token", String(16)),
               Column("queue", String(12)),                      # None, "In Progress" or "Completed"
               Column("serving_day", String(10), unique=True),   # allows one "In Progress" per day
               Column("consent", Boolean, nullable=False, default=False),
               Column("version", Integer, nullable=False, default=0),  # +1 on each reschedule
               Column("changed_at", DateTime),
               sqlite_autoincrement=True)
notifications = Table("notifications", meta,
                      Column("key", String(100), primary_key=True),
                      Column("status", String(10), nullable=False))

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
            for t in meta.tables:
                c.execute(text(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY"))
    _backfill(engine)
    return engine

def _add_token(c, appt_id, consent=False, changed_at=None):
    n = c.execute(insert(tokens).values(appt_id=appt_id, consent=consent,
                                        changed_at=changed_at)).inserted_primary_key[0]
    token = f"THY{n:03d}"
    c.execute(update(tokens).where(tokens.c.number == n).values(token=token))
    return token

def _backfill(engine):
    """Give tokens to confirmed appointments made before tokens existed (no consent, so no messages)."""
    with engine.connect() as c:
        missing = list(c.scalars(select(table.c.id).where(live, table.c.id.not_in(select(tokens.c.appt_id)))
                                 .order_by(table.c.day, table.c.time)))
    for appt_id in missing:
        try:
            with engine.begin() as c:
                _add_token(c, appt_id)
        except IntegrityError:
            pass  # another app instance got there first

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

def book(engine, day, time, name, email, phone, current, consent=False):
    _check(engine, day, time, current)
    row = dict(id=f"APT-{day:%Y%m%d}-{secrets.token_hex(4).upper()}", day=day.isoformat(), time=time,
               name=name.strip(), email=email.strip().lower(), phone=phone.strip(), status="Confirmed")
    try:
        with engine.begin() as c:
            c.execute(insert(table).values(**row))
            token = _add_token(c, row["id"], consent, current)  # same transaction as the booking
    except IntegrityError:
        raise BookingError("Not booked: the slot was just taken, or this email already has an appointment that day.")
    return get(engine, row["id"]) | {"token": token}

def _change(engine, appt_id, token_values, **values):
    busy = select(tokens.c.appt_id).where(tokens.c.queue.is_not(None))
    with engine.begin() as c:
        done = c.execute(update(table).where(table.c.id == appt_id, live, table.c.id.not_in(busy))
                         .values(**values)).rowcount
        if done:
            c.execute(update(tokens).where(tokens.c.appt_id == appt_id).values(**token_values))
    if not done:
        raise BookingError("This appointment is cancelled, in progress or completed.")

def cancel(engine, appt_id):
    _change(engine, appt_id, {"serving_day": None}, status="Cancelled")

def reschedule(engine, appt_id, day, time, current):
    _check(engine, day, time, current)
    try:
        _change(engine, appt_id, {"version": tokens.c.version + 1, "changed_at": current},
                day=day.isoformat(), time=time)
    except IntegrityError:
        raise BookingError("Not moved: the slot was just taken, or the patient already has a booking that day.")

def set_queue(engine, appt_id, queue, today):
    """queue: "In Progress" (now serving), "Completed", or None (back to waiting)."""
    before = {"In Progress": tokens.c.queue.is_(None), "Completed": tokens.c.queue == "In Progress",
              None: tokens.c.queue == "In Progress"}[queue]
    todays = select(table.c.id).where(table.c.day == today.isoformat(), live)
    try:
        with engine.begin() as c:
            done = c.execute(update(tokens).where(tokens.c.appt_id == appt_id, tokens.c.appt_id.in_(todays), before)
                             .values(queue=queue, serving_day=today.isoformat() if queue == "In Progress" else None)
                             ).rowcount
    except IntegrityError:
        raise BookingError("Another token is in progress. Complete it or return it to waiting first.")
    if not done:
        raise BookingError("That change is not allowed. Only today's confirmed appointments can be updated.")

def queue_status(row, today):
    if row["status"] == "Cancelled":
        return "Cancelled"
    return row["queue"] or ("Waiting" if row["day"] == today.isoformat() else "Confirmed")

def live_view(rows, mine, current):
    """What a patient may see: token numbers and counts only, never other people's details."""
    today = current.date()
    todays = [r for r in rows if r["day"] == today.isoformat() and r["status"] == "Confirmed"]
    serving = next((r for r in todays if r["queue"] == "In Progress"), None)
    waiting = [r for r in todays if not r["queue"]]
    status = queue_status(mine, today)
    ahead, note = None, ""
    if status == "Waiting":  # the queue follows appointment time, not token number
        ahead = sum(r["time"] < mine["time"] for r in waiting) + bool(serving)
        start = datetime.fromisoformat(f"{mine['day']}T{mine['time']}")
        minutes = max(int((start - current).total_seconds() // 60), ahead * 30, 0)
        note = f"About {minutes} minutes (estimate)" if minutes else "You are due now"
    elif status == "Confirmed":
        note = f"Your appointment is on {mine['day']}"
    elif status == "In Progress":
        note = "It is your turn"
    return {"token": mine["token"], "status": status, "serving": serving["token"] if serving else "None",
            "waiting": len(waiting), "ahead": ahead, "note": note}

def phone_digits(phone):
    """Digits with country code. A bare 8-digit number is treated as Singapore."""
    d = "".join(ch for ch in phone if ch.isdigit()).removeprefix("00")
    return "65" + d if len(d) == 8 and not phone.strip().startswith("+") else d

def find_own(engine, token, phone):
    return next((r for r in appointments(engine) if r["token"] == token.strip().upper()
                 and phone_digits(r["phone"]) == phone_digits(phone)), None)

def appointments(engine):
    with engine.connect() as c:
        return [dict(r) for r in c.execute(_joined().order_by(table.c.day, table.c.time)).mappings()]

def _joined():
    extra = [tokens.c[k] for k in ("token", "queue", "consent", "version", "changed_at")]
    return select(table, *extra).join_from(table, tokens, table.c.id == tokens.c.appt_id, isouter=True)

def get(engine, appt_id):
    with engine.connect() as c:
        return dict(c.execute(_joined().where(table.c.id == appt_id)).mappings().one())

def label(time):
    start = datetime.strptime(time, "%H:%M")
    return f"{start:%I:%M %p} – {start + timedelta(minutes=30):%I:%M %p}"
