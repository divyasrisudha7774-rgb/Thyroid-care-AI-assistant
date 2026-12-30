"""Rule-based chat, value extraction and explanations. No AI API."""
import re
from rag import retrieve

NAMES = r"\b((?:(?:free|total)\s+)?(?:t3|t4|triiodothyronine|thyroxine)|ft3|ft4|tsh|thyroid[\s-]stimulating hormone|anti[\s-]?tpo)\b"
NUM = r"\d+(?:\.\d+)?"
NOT_NAMES = {"hi", "hello", "hey", "yes", "no", "ok", "okay", "thanks", "tired", "fine", "good", "sick", "not", "pregnant", "worried", "help"}

def reply(text, name, rows):
    t = text.lower().strip(" !.")
    if re.search(r"chest pain|faint|can.?t breathe|difficulty breathing|confus|suicid", t):
        return "This may be an emergency. Please call your local emergency number or go to the nearest hospital now.", name
    if re.search(r"\bappointment|\bbook(ing)?\b", t):
        return "Open the 📅 Book Appointment tab to choose your preferred dates and a time slot.", name
    m = re.search(r"(?:my name is|call me)\s+([^\W\d_]+)", text, re.I)
    if not m and not name:
        m = re.fullmatch(r"(?:i am |i'm )?([^\W\d_]{2,20})", text.strip(" !."), re.I)
    if m and m[1].lower() not in NOT_NAMES:
        return f"Nice to meet you, {m[1].title()}! What would you like to know?", m[1].title()
    you = f", {name}" if name else ""
    if re.fullmatch(r"(hi|hello|hey|good (morning|afternoon|evening))( there)?", t):
        return f"Hello{you}! Welcome. " + ("How can I help you?" if name else "What is your name?"), name
    if re.match(r"(thanks|thank you|bye|goodbye)", t):
        return f"You are welcome{you}. Take care.", name
    if rows and re.search(r"my (result|report|value|test)", t):
        return "\n\n".join(explain(r) for r in rows), name
    found = retrieve(text)
    if found:
        return found + "\n\nThis is general information. Please ask a doctor about your own case.", name
    return "Sorry, I do not have information on that. I can answer basic questions about the thyroid and its tests.", name

def extract(text):
    rows = []
    for line in text.splitlines():
        m = re.search(NAMES, line, re.I)
        if not m:
            continue
        rest = re.sub(r"\([^)]*[A-Za-z][^)]*\)", " ", line[m.end():]).replace(",", "")
        low = high = ""
        r = re.search(rf"({NUM})\s*(?:-|–|—|to)\s*({NUM})", rest)
        lim = re.search(rf"([<>])\s*=?\s*({NUM})", rest)
        if r:
            low, high = r[1], r[2]
            rest = rest.replace(r[0], " ")
        elif lim:
            low, high = (lim[2], "") if lim[1] == ">" else ("", lim[2])
            rest = rest.replace(lim[0], " ")
        v = re.search(rf"(?<![A-Za-z\d.^])({NUM})", rest)
        if v:
            unit = re.search(r"(?:[µμu]?IU|mIU|[pn]mol|[pnµμu]g|IU)\s*/\s*(?:m?d?L|mL)", rest, re.I)
            rows.append({"test": m[1], "value": v[1], "unit": unit[0] if unit else "", "low": low, "high": high})
    return rows

def explain(r):
    return f"{r['test']}: {r['value']} {r['unit']} is {r['result'].lower()}."

def sections(rows):
    def get(*keys):
        return next((r["result"] for r in rows if any(k in r["test"].lower() for k in keys)), None)
    tsh, t4, t3 = get("tsh", "stimulating"), get("t4", "thyroxine"), get("t3", "triiodo")
    high, low, ok = "Above range", "Below range", "Within range"
    if tsh == high and t4 == low: c = "This pattern can be seen with an underactive thyroid (hypothyroidism)."
    elif tsh == low and high in (t4, t3): c = "This pattern can be seen with an overactive thyroid (hyperthyroidism)."
    elif tsh in (high, low) and t4 == ok and (tsh == high or t3 == ok):
        c = f"This pattern can be seen with subclinical {'hypo' if tsh == high else 'hyper'}thyroidism."
    elif tsh == ok and t4 in (ok, None) and t3 in (ok, None): c = "The assessed values do not show a clear thyroid problem."
    else: c = "No clear pattern can be identified. A doctor should review these results."
    return {"summary": f"{len(rows)} test value(s) were reviewed.",
            "explanation": "\n".join(explain(r) for r in rows),
            "conditions": c + " This is not a diagnosis.",
            "stage": "A clinical stage cannot be determined from these values alone.",
            "treatment": "Depending on the cause, a doctor may advise repeat testing, hormone replacement, antithyroid treatment or specialist care.",
            "next_steps": "Show your original report to a doctor. Tell them your symptoms, medicines, supplements (such as biotin) and any pregnancy. Missing tests or ranges may need to be checked."}
