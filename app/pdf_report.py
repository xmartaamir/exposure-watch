"""Downloadable PDF report (step 4, Pro).

Builds a real PDF with fpdf2 from the latest stored scan: domain,
date, each check with its status, plain-language explanation, the
detail found, and numbered fix steps. Nothing is invented here --
the PDF shows exactly what the last scan found, including an honest
COULD NOT CHECK when the network was unreachable.
"""

from datetime import datetime, timezone

from fpdf import FPDF

from .alerts import CHECK_NAMES, STATUS_LABELS


def _clean(text) -> str:
    """Make text safe for fpdf2's core (latin-1) fonts."""
    text = str(text or "")
    text = text.replace("\u2014", "-").replace("\u2013", "-")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2019", "'").replace("\u2026", "...")
    return text.encode("latin-1", "replace").decode("latin-1")


def generate_pdf(domain_row, scan, results, generated_at=None) -> bytes:
    """Return the PDF bytes for one domain's latest scan."""
    generated_at = generated_at or datetime.now(timezone.utc)
    domain = domain_row["domain"]
    scan_date = scan["created_at"] if scan is not None else "not scanned yet"

    pdf = FPDF()
    # Uncompressed streams keep the file simple and text-inspectable.
    pdf.set_compression(False)
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    pdf.set_font("helvetica", "B", 20)
    pdf.cell(pdf.epw, 10, "Exposure Watch - Security Report", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 12)
    pdf.cell(pdf.epw, 8, _clean(f"Domain: {domain}"), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(pdf.epw, 8, _clean(f"Last checked (UTC): {scan_date}"),
             new_x="LMARGIN", new_y="NEXT")
    pdf.cell(
        pdf.epw, 8,
        _clean(f"Report generated (UTC): {generated_at.strftime('%Y-%m-%d %H:%M')}"),
        new_x="LMARGIN", new_y="NEXT",
    )
    pdf.ln(4)

    if not results:
        pdf.set_font("helvetica", "", 12)
        pdf.multi_cell(
            pdf.epw, 7,
            "No checks have run for this domain yet. "
            "Run the checks in Exposure Watch, then download this report again.",
        )
        return bytes(pdf.output())

    for result in results:
        name = CHECK_NAMES.get(result["check_key"], result["check_key"])
        status = STATUS_LABELS.get(result["status"], result["status"])
        pdf.set_font("helvetica", "B", 14)
        pdf.cell(pdf.epw, 9, _clean(f"{name}: {status}"),
                 new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("helvetica", "", 11)
        pdf.multi_cell(pdf.epw, 6, _clean(result["explanation"]))
        if result.get("detail"):
            pdf.set_font("helvetica", "I", 10)
            pdf.multi_cell(pdf.epw, 6, _clean(f"Detail: {result['detail']}"))
            pdf.set_font("helvetica", "", 11)
        fix_steps = result.get("fix_steps") or []
        if fix_steps:
            pdf.cell(pdf.epw, 7, "How to fix it:", new_x="LMARGIN", new_y="NEXT")
            for number, step in enumerate(fix_steps, start=1):
                pdf.multi_cell(pdf.epw, 6, _clean(f"{number}. {step}"))
        else:
            pdf.multi_cell(pdf.epw, 6, "No action needed for this check.")
        pdf.ln(4)

    pdf.set_font("helvetica", "I", 9)
    pdf.multi_cell(
        pdf.epw, 5,
        "Exposure Watch checks email impersonation (DMARC), the SSL "
        "certificate and the SPF record, and explains each result in "
        "plain language. A COULD NOT CHECK status means the check "
        "could not reach DNS or the website at scan time - run the "
        "checks again later.",
    )
    return bytes(pdf.output())
