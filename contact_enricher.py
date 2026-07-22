"""Website Contact Extractor — pulls emails and social links from a business's own site.

Static-page fetch via requests + BeautifulSoup (no browser needed): business
sites rarely need JS rendering to expose contact info, and staying off
Playwright here keeps bulk enrichment fast. Checks the homepage plus a few
common contact-ish pages.
"""

import re

import requests
from bs4 import BeautifulSoup

CONTACT_PATHS = ["", "/contact", "/contact-us", "/about", "/about-us"]

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
SOCIAL_PATTERNS = {
    "linkedin": re.compile(r"https?://(www\.)?linkedin\.com/[^\s\"'<>]+", re.I),
    "facebook": re.compile(r"https?://(www\.)?facebook\.com/[^\s\"'<>]+", re.I),
    "twitter": re.compile(r"https?://(www\.)?(twitter|x)\.com/[^\s\"'<>]+", re.I),
    "instagram": re.compile(r"https?://(www\.)?instagram\.com/[^\s\"'<>]+", re.I),
}

# Placeholder/tracking-pixel addresses that show up in scraped HTML but aren't real contacts —
# "example@domain.com" and friends are extremely common as <input placeholder="..."> text.
EMAIL_BLOCKLIST_SUBSTRINGS = [
    "example.com",
    "domain.com",
    "yourdomain",
    "sentry.io",
    "wixpress.com",
    ".png",
    ".jpg",
    ".gif",
]
EMAIL_BLOCKLIST_LOCAL_PARTS = {"example", "yourname", "youremail", "yourcompany", "test", "email", "name", "user"}

REQUEST_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}


def _normalize_base_url(url):
    if not url:
        return ""
    if not url.startswith("http"):
        url = "https://" + url
    return url.rstrip("/")


def _fetch(url, timeout=10):
    try:
        resp = requests.get(url, timeout=timeout, headers=REQUEST_HEADERS)
        if resp.status_code < 400:
            return resp.text
    except requests.RequestException:
        pass
    return ""


def _extract_emails(html):
    found = set()
    for match in EMAIL_RE.findall(html):
        email = match.lower()
        if any(bad in email for bad in EMAIL_BLOCKLIST_SUBSTRINGS):
            continue
        local_part = email.split("@", 1)[0]
        if local_part in EMAIL_BLOCKLIST_LOCAL_PARTS:
            continue
        found.add(email)
    return found


def _extract_socials(html):
    socials = {}
    for platform, pattern in SOCIAL_PATTERNS.items():
        match = pattern.search(html)
        if match:
            socials[platform] = match.group(0).rstrip("/\"'")
    return socials


def enrich_website(url, max_pages=3, timeout=10):
    """Fetch a business's homepage (+ a couple of contact-ish pages) for emails/socials.

    Returns {"emails": [...], "linkedin": "", "facebook": "", "twitter": "", "instagram": ""}.
    Stops early once an email has been found — extra pages are only fetched if the
    homepage comes up empty.
    """
    base_url = _normalize_base_url(url)
    result = {"emails": [], "linkedin": "", "facebook": "", "twitter": "", "instagram": ""}
    if not base_url:
        return result

    all_emails = set()
    pages_tried = 0

    for path in CONTACT_PATHS:
        if pages_tried >= max_pages:
            break
        html = _fetch(base_url + path, timeout=timeout)
        pages_tried += 1
        if not html:
            continue

        text = BeautifulSoup(html, "html.parser").get_text(" ")
        all_emails |= _extract_emails(text) | _extract_emails(html)

        for platform, link in _extract_socials(html).items():
            if not result[platform]:
                result[platform] = link

        if all_emails:
            break

    result["emails"] = sorted(all_emails)
    return result
