import io
from datetime import date
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

DISCLAIMER = ("This report is for education only. It was created by AI and may contain errors, including "
              "errors in reading your document. It is not a diagnosis or a prescription. Please show your "
              "original report to a qualified doctor, who must make all treatment decisions.")

def flag(value, low, high):
    """Compare in code, not with the AI. Missing or non-numeric data is never guessed."""
    try:
        v = float(str(value).replace(",", ""))
    except ValueError:
        return "Not assessed"
    def num(x):
        try: return float(x)
        except (TypeError, ValueError): return None
    lo, hi = num(low), num(high)
    if lo is None and hi is None: return "No reference range"
    if lo is not None and v < lo: return "Below range"
    if hi is not None and v > hi: return "Above range"
    return "Within range"

def build_pdf(patient, rows, sections):
    buf, s = io.BytesIO(), getSampleStyleSheet()
    p = lambda t, st="BodyText": Paragraph(escape(str(t)).replace("\n", "<br/>"), s[st])
    def table(data, widths):
        return Table([[p(c) for c in r] for r in data], colWidths=widths, repeatRows=1,
                     style=[("GRID", (0, 0), (-1, -1), .5, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")])
    story = [p("Thyroid-care AI assistant - Thyroid Summary Report", "Title"), p(f"Date: {date.today():%d %B %Y}"),
             p("1. Patient Information", "Heading2"), table(list(patient.items()), [120, 330]),
             p("2. Uploaded Report Summary", "Heading2"), p(sections["summary"]),
             p("3. Extracted Thyroid Test Values", "Heading2"),
             table([["Test", "Value", "Unit"]] + [[r["test"], r["value"], r["unit"]] for r in rows], [200, 125, 125]),
             p("4. Reference Range Comparison", "Heading2"),
             table([["Test", "Low", "High", "Result"]] + [[r["test"], r["low"], r["high"], r["result"]] for r in rows], [170, 80, 80, 120])]
    for title, key in [("5. AI Explanation of Results", "explanation"), ("6. Possible Thyroid Conditions", "conditions"),
                       ("7. Clinical Stage", "stage"), ("8. Treatment and Management Information", "treatment"),
                       ("9. Recommended Next Steps", "next_steps")]:
        story += [p(title, "Heading2"), p(sections[key])]
    story += [p("10. Medical Disclaimer", "Heading2"), p(DISCLAIMER), Spacer(1, 12)]
    SimpleDocTemplate(buf, title="Thyroid-care AI assistant Report").build(story)
    return buf.getvalue()
