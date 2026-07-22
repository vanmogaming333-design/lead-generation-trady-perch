"""Orchestrates the local Google Maps scraper and website contact enricher into leads.

Kept as one module with the same public interface the app already used (Apify
previously did Maps-scraping and contact-enrichment in a single actor call) so
the rest of the app didn't need to change when that got replaced with two
local steps: local_scraper.scrape_google_maps() + contact_enricher.enrich_website().
"""

import pandas as pd

from contact_enricher import enrich_website
from local_scraper import scrape_google_maps

LEAD_COLUMNS = [
    "contact_name",
    "contact_title",
    "email",
    "company",
    "category",
    "website",
    "company_phone",
    "contact_linkedin",
    "address",
    "city",
    "state",
    "postal_code",
    "country",
    "rating",
    "reviews",
    "google_maps_url",
]


class ScraperError(Exception):
    """Raised when a Google Maps scrape fails outright."""


def run_google_maps_scraper(search_terms, location, max_results=20, min_rating=None, skip_closed=True, find_emails=True):
    """Scrape Google Maps locally for each search term, then enrich each website for contacts.

    Returns a list of raw listing dicts (see local_scraper.scrape_google_maps
    for the base shape, plus "emails" and "linkedin" from enrichment).
    """
    all_listings = []
    seen_names = set()

    for term in search_terms:
        try:
            listings = scrape_google_maps(
                term, location, max_results=max_results, skip_closed=skip_closed, min_rating=min_rating
            )
        except Exception as exc:
            raise ScraperError(f"Google Maps scrape failed for '{term}': {exc}") from exc

        for listing in listings:
            if listing["name"] in seen_names:
                continue
            seen_names.add(listing["name"])
            all_listings.append(listing)

    for listing in all_listings:
        if find_emails and listing.get("website"):
            contacts = enrich_website(listing["website"])
            listing["emails"] = contacts["emails"]
            listing["linkedin"] = contacts["linkedin"]
        else:
            listing["emails"] = []
            listing["linkedin"] = ""

    return all_listings


def leads_to_dataframe(listings):
    """Flatten scraped+enriched listings into one row per valid email found.

    A business with no findable email gets a single row with a blank email —
    the UI's "only show leads with an email" filter drops those if it's on.
    """
    rows = []
    for listing in listings:
        base = {
            "contact_name": "",
            "contact_title": "",
            "company": listing.get("name", ""),
            "category": listing.get("category", ""),
            "website": listing.get("website") or "",
            "company_phone": listing.get("phone", ""),
            "contact_linkedin": listing.get("linkedin", ""),
            "address": listing.get("address", ""),
            "city": listing.get("city", ""),
            "state": listing.get("state", ""),
            "postal_code": listing.get("postal_code", ""),
            "country": listing.get("country", ""),
            "rating": listing.get("rating", ""),
            "reviews": listing.get("reviews", ""),
            "google_maps_url": listing.get("google_maps_url", ""),
        }

        emails = listing.get("emails") or []
        if emails:
            for email in emails:
                rows.append({**base, "email": email})
        else:
            rows.append({**base, "email": ""})

    return pd.DataFrame(rows, columns=LEAD_COLUMNS)
