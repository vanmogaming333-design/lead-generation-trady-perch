"""Shared email template rendering used by both the dashboard and the campaign sender."""

DEFAULT_FALLBACK_LINE = "I came across {company} and wanted to reach out."


def render_template(template, lead, personalized_line):
    """Fill {contact_name}, {contact_title}, {company}, {personalized_line} placeholders."""
    contact_name = (lead.get("contact_name") or "").strip()
    company = (lead.get("company") or "your business").strip() or "your business"
    line = personalized_line or DEFAULT_FALLBACK_LINE.format(company=company)

    values = {
        "contact_name": contact_name or "there",
        "contact_title": (lead.get("contact_title") or "").strip(),
        "company": company,
        "personalized_line": line,
    }
    return template.format(**values)
