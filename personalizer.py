"""Scrape a lead's website and use Groq to write a personalized email opener."""

import re

import requests
from bs4 import BeautifulSoup
from groq import Groq

GROQ_MODEL = "llama-3.3-70b-versatile"

SYSTEM_PROMPT = (
    "Reply with exactly one sentence and nothing else: no preamble, no meta-commentary about "
    "what you're about to write, no explanation, no quotation marks — just the sentence itself. "
    "The sentence is a casual opening line for a cold outreach email, written like a real person "
    "who briefly glanced at the business's site and noticed one concrete, specific detail — not "
    "a testimonial or review. Never use generic filler like 'I hope this finds you well'. Never "
    "mention that you researched them or read their website. Avoid corporate/review-speak like "
    "'commendable', 'truly', 'I appreciate the effort', 'stood out', 'impressive' — keep it plain "
    "and specific, the way you'd casually mention something to a friend.\n\n"
    "Example of the expected tone and format (not content to copy):\n"
    "Saw you just added evening appointments at your Riverside location — smart move for people "
    "who can't get away during the workday."
)


def fetch_website_text(url, timeout=8, max_chars=3000):
    """Fetch and clean visible text from a business website homepage. Returns '' on failure."""
    if not url:
        return ""
    if not url.startswith("http"):
        url = "https://" + url
    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
    except requests.RequestException:
        return ""

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "noscript"]):
        tag.decompose()

    title = soup.title.string.strip() if soup.title and soup.title.string else ""
    meta_desc = ""
    meta_tag = soup.find("meta", attrs={"name": "description"})
    if meta_tag and meta_tag.get("content"):
        meta_desc = meta_tag["content"].strip()

    body_text = re.sub(r"\s+", " ", soup.get_text(separator=" ", strip=True))

    combined = " | ".join(part for part in [title, meta_desc, body_text] if part)
    return combined[:max_chars]


def generate_personalized_line(lead, api_key, model=GROQ_MODEL):
    """Return a one-sentence personalized opener for this lead, or '' on failure."""
    website_text = fetch_website_text(lead.get("website", ""))

    context_parts = [f"Business name: {lead.get('company', '')}"]
    if lead.get("category"):
        context_parts.append(f"Category: {lead['category']}")
    if lead.get("city"):
        context_parts.append(f"City: {lead['city']}")
    if lead.get("contact_name"):
        context_parts.append(f"Contact: {lead['contact_name']} ({lead.get('contact_title', '')})")
    if website_text:
        context_parts.append(f"Website content: {website_text}")

    user_content = "\n".join(context_parts)

    try:
        client = Groq(api_key=api_key)
        completion = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
            max_tokens=100,
            temperature=0.7,
        )
        return completion.choices[0].message.content.strip().strip('"')
    except Exception:
        return ""
