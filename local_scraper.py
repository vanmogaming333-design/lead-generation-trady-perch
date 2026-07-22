"""Local, free Google Maps scraper using Playwright — no API keys, no per-request cost.

Two phases: (1) scroll the search-results list to collect basic listing info
(name, rating, category, map URL) — the collapsed list cards don't expose
phone/website; (2) visit each listing's own page to pull phone, website, and
full address.

Google's Maps markup isn't publicly documented and shifts periodically. The
selectors below were verified against a live page during development — if
scraping stops finding results, they're the first thing to recheck.
"""

import random
import re
import time

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

STEALTH_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
window.chrome = { runtime: {} };
Object.defineProperty(navigator, 'languages', {get: () => ['en-US', 'en']});
Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
"""

CONSENT_BUTTON_LABELS = ["Accept all", "I agree", "Reject all"]
LISTING_CARD_SELECTOR = "div.Nv2PK"
MAX_STAGNANT_SCROLLS = 4


def _human_delay(min_s=1.5, max_s=3.5):
    time.sleep(random.uniform(min_s, max_s))


def _dismiss_consent(page):
    """Google sometimes shows a cookie-consent interstitial before Maps loads."""
    for label in CONSENT_BUTTON_LABELS:
        try:
            btn = page.get_by_role("button", name=label)
            if btn.count() > 0:
                btn.first.click(timeout=3000)
                _human_delay(0.5, 1.5)
                return
        except Exception:
            continue


def _new_stealth_context(playwright):
    browser = playwright.chromium.launch(
        headless=True,
        args=["--disable-blink-features=AutomationControlled"],
    )
    context = browser.new_context(
        user_agent=USER_AGENT,
        viewport={"width": 1920, "height": 1080},
        locale="en-US",
    )
    context.add_init_script(STEALTH_INIT_SCRIPT)
    return browser, context


def _parse_list_card(card):
    """Extract name/rating/category/closed/maps_url from a search-results card."""
    link = card.locator("a.hfpxzc").first
    name = (link.get_attribute("aria-label") or "").strip()
    maps_url = link.get_attribute("href") or ""

    text = card.inner_text()
    # Only a real business closure, not "Closed · Opens 8am" (i.e. outside hours right now).
    closed = bool(re.search(r"Permanently closed|Temporarily closed", text))

    rating = None
    rating_match = re.search(r"^(\d\.\d)$", text, re.M)
    if rating_match:
        rating = float(rating_match.group(1))

    category = ""
    cat_match = re.search(r"^([A-Za-z][\w &'/-]*?)\s*·", text, re.M)
    if cat_match:
        category = cat_match.group(1).strip()

    return {
        "name": name,
        "google_maps_url": maps_url,
        "rating": rating,
        "category": category,
        "closed": closed,
    }


def _extract_full_address(main_text):
    """Pick the line that looks like a full postal address from a place page's text."""
    for line in main_text.split("\n"):
        line = line.strip()
        if line.count(",") >= 2 and "·" not in line and not line.lower().startswith(("closed", "open")):
            return line
    return ""


def _parse_address_parts(address):
    """Best-effort split of a full address string into city/state/postal_code/country."""
    parts = {"city": "", "state": "", "postal_code": "", "country": ""}
    if not address:
        return parts
    segments = [s.strip() for s in address.split(",")]
    if len(segments) >= 4:
        parts["country"] = segments[-1]
        state_zip = segments[-2].split()
        if state_zip:
            parts["state"] = state_zip[0]
            if len(state_zip) > 1:
                parts["postal_code"] = " ".join(state_zip[1:])
        parts["city"] = segments[-3]
    elif len(segments) == 3:
        parts["city"] = segments[-2]
        state_zip = segments[-1].split()
        if state_zip:
            parts["state"] = state_zip[0]
            if len(state_zip) > 1:
                parts["postal_code"] = " ".join(state_zip[1:])
    return parts


def _scrape_listing_details(context, maps_url):
    """Visit one place's own page to pull phone, website, and full address."""
    details = {"phone": "", "website": "", "address": ""}
    if not maps_url:
        return details

    page = context.new_page()
    try:
        page.goto(maps_url, timeout=30000)
        _dismiss_consent(page)
        page.wait_for_selector("div[role='main']", timeout=15000)
        _human_delay(1.0, 2.5)

        website_link = page.locator("a[data-item-id='authority']").first
        if website_link.count() > 0:
            details["website"] = website_link.get_attribute("href") or ""

        phone_btn = page.locator("button[data-item-id^='phone:']").first
        if phone_btn.count() > 0:
            item_id = phone_btn.get_attribute("data-item-id") or ""
            details["phone"] = item_id.replace("phone:tel:", "").strip()

        main_text = page.locator("div[role='main']").first.inner_text()
        details["address"] = _extract_full_address(main_text)
    except Exception:
        pass
    finally:
        page.close()

    return details


def scrape_google_maps(query, location, max_results=20, skip_closed=True, min_rating=None):
    """Scrape Google Maps for businesses matching `query` in `location`.

    Returns a list of dicts with: name, address, city, state, postal_code,
    country, phone, website, rating, category, google_maps_url. `reviews` is
    always None — Google doesn't expose a review count in the list view, and
    fetching it would require an extra step per listing that isn't worth the
    added time for a field this tool doesn't otherwise use.
    """
    search_text = f"{query} in {location}".replace(" ", "+")
    listings = []
    seen_names = set()

    with sync_playwright() as p:
        browser, context = _new_stealth_context(p)
        page = context.new_page()

        try:
            page.goto(f"https://www.google.com/maps/search/{search_text}", timeout=30000)
            _dismiss_consent(page)
            feed = page.locator('div[role="feed"]')
            feed.wait_for(timeout=20000)
        except PlaywrightTimeoutError:
            browser.close()
            return []

        previous_count = 0
        stagnant_rounds = 0
        while len(listings) < max_results and stagnant_rounds < MAX_STAGNANT_SCROLLS:
            cards = page.locator(LISTING_CARD_SELECTOR)
            count = cards.count()

            for i in range(previous_count, count):
                if len(listings) >= max_results:
                    break
                try:
                    parsed = _parse_list_card(cards.nth(i))
                except Exception:
                    continue

                if not parsed["name"] or parsed["name"] in seen_names:
                    continue
                seen_names.add(parsed["name"])

                if skip_closed and parsed["closed"]:
                    continue
                if min_rating and (parsed["rating"] is None or parsed["rating"] < float(min_rating)):
                    continue

                listings.append(parsed)

            previous_count = count
            feed.evaluate("el => el.scrollTop = el.scrollHeight")
            _human_delay(1.5, 3.0)

            new_count = page.locator(LISTING_CARD_SELECTOR).count()
            stagnant_rounds = stagnant_rounds + 1 if new_count <= count else 0

        results = []
        for listing in listings:
            details = _scrape_listing_details(context, listing["google_maps_url"])
            address_parts = _parse_address_parts(details["address"])
            results.append(
                {
                    "name": listing["name"],
                    "address": details["address"],
                    "city": address_parts["city"],
                    "state": address_parts["state"],
                    "postal_code": address_parts["postal_code"],
                    "country": address_parts["country"],
                    "phone": details["phone"],
                    "website": details["website"],
                    "rating": listing["rating"],
                    "reviews": None,
                    "category": listing["category"],
                    "google_maps_url": listing["google_maps_url"],
                }
            )
            _human_delay(2.0, 4.5)

        browser.close()

    return results
