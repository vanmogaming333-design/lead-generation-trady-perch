"""Streamlit dashboard: search Google Maps for leads and export them as CSV."""

import os
import signal
import subprocess
import sys
from datetime import datetime

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from auth import render_logout_button, require_login
from email_template import render_template
from personalizer import generate_personalized_line
from scraper import ScraperError, leads_to_dataframe, run_google_maps_scraper

load_dotenv()

CAMPAIGNS_DIR = "campaigns"

DEFAULT_SUBJECT = "Quick idea for {company}"
DEFAULT_BODY = (
    "Hi {contact_name},\n\n"
    "{personalized_line}\n\n"
    "I'm reaching out from Tradyperch — we build websites, apps, and AI agents "
    "(voice agents, WhatsApp agents, and more) for businesses like {company}.\n\n"
    "If that sounds useful, happy to share a few examples — just reply to this email.\n\n"
    "Best,\nTradyperch\n\n"
    "P.S. If you'd rather not hear from us again, just reply and let me know."
)

st.set_page_config(page_title="Lead Finder", page_icon="📍", layout="wide")

require_login()

top_col1, top_col2 = st.columns([6, 1])
with top_col1:
    st.title("📍 Lead Finder")
with top_col2:
    render_logout_button()
st.caption(
    "Search Google Maps for businesses and export them as leads for your cold email campaigns. "
    "Scraped locally — no API keys, no per-search cost."
)

with st.form("search_form"):
    col1, col2 = st.columns(2)
    with col1:
        keywords_raw = st.text_area(
            "What are you looking for? (one per line)",
            value="dentist",
            height=100,
            help="Business type or search term, e.g. 'dentist', 'law firm', 'gym'. "
            "Add multiple lines to search several categories at once.",
        )
    with col2:
        location = st.text_input("Location", value="Austin, TX, USA", help="City, region, or country to search in.")

    col3, col4 = st.columns(2)
    with col3:
        max_results = st.number_input("Max results per search term", min_value=1, max_value=500, value=20, step=10)
    with col4:
        min_rating = st.selectbox("Minimum rating", ["Any", "2", "2.5", "3", "3.5", "4", "4.5"], index=0)

    col5, col6 = st.columns(2)
    with col5:
        skip_closed = st.checkbox("Skip closed businesses", value=True)
    with col6:
        only_without_website = st.checkbox(
            "Only businesses WITHOUT a website",
            value=False,
            help="We sell website/app builds, so a business that already has a site is a weak lead. "
            "Note: email-finding relies on scraping the business's own site, so leads without "
            "one will have a lower hit rate for findable emails.",
        )

    only_with_email = st.checkbox(
        "Only show leads with an email",
        value=True,
        help="Not every business has a publicly findable email — hide the ones without one.",
    )

    submitted = st.form_submit_button("🔎 Find Leads", use_container_width=True)

if submitted:
    keywords = [k.strip() for k in keywords_raw.splitlines() if k.strip()]
    if not keywords or not location.strip():
        st.warning("Enter at least one search term and a location.")
    else:
        with st.spinner(
            f"Searching Google Maps for {', '.join(keywords)} in {location}… "
            "a real browser is doing this locally, so larger searches can take several minutes."
        ):
            try:
                items = run_google_maps_scraper(
                    search_terms=keywords,
                    location=location,
                    max_results=int(max_results),
                    min_rating=None if min_rating == "Any" else min_rating,
                    skip_closed=skip_closed,
                    find_emails=True,
                )
            except ScraperError as e:
                st.error(str(e))
                items = None

        if items is not None:
            df = leads_to_dataframe(items)
            st.session_state["places_scraped"] = len(items)
            st.session_state["emails_found"] = int((df["email"] != "").sum())
            if only_without_website:
                df = df[df["website"] == ""]
            if only_with_email:
                df = df[df["email"] != ""]
            st.session_state["leads_df"] = df

if "leads_df" in st.session_state:
    df = st.session_state["leads_df"]
    st.success(f"Found {len(df)} leads.")
    st.caption(
        f"Scraped {st.session_state.get('places_scraped', '?')} businesses; "
        f"{st.session_state.get('emails_found', '?')} contacts had a findable email."
    )
    st.dataframe(df, use_container_width=True)
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    st.download_button(
        "⬇️ Download CSV",
        data=csv_bytes,
        file_name=f"leads_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
        mime="text/csv",
        use_container_width=True,
    )

    mailable_df = df[df["email"].str.strip() != ""].drop_duplicates(subset="email")

    st.divider()
    st.header("✉️ Compose & Send")

    if mailable_df.empty:
        st.info("No leads with an email address to send to yet.")
    else:
        groq_key = os.getenv("GROQ_API_KEY", "")
        gmail_address = os.getenv("GMAIL_ADDRESS", "")
        gmail_app_password = os.getenv("GMAIL_APP_PASSWORD", "")
        missing = [
            name
            for name, val in [
                ("GROQ_API_KEY", groq_key),
                ("GMAIL_ADDRESS", gmail_address),
                ("GMAIL_APP_PASSWORD", gmail_app_password),
            ]
            if not val
        ]
        if missing:
            st.warning(f"Add {', '.join(missing)} to your `.env` file to enable sending. See README for setup steps.")

        st.caption(f"{len(mailable_df)} leads have an email address and can be emailed.")

        subject_template = st.text_input("Subject line", value=DEFAULT_SUBJECT)
        body_template = st.text_area("Email body", value=DEFAULT_BODY, height=280)
        st.caption("Placeholders: {contact_name}, {contact_title}, {company}, {personalized_line}")

        interval_minutes = st.number_input("Minutes between each send", min_value=1, max_value=120, value=5)

        preview_col, send_col = st.columns(2)

        with preview_col:
            if st.button("👀 Preview personalization (first 3 leads)", use_container_width=True):
                if not groq_key:
                    st.error("No Groq API key found. Add `GROQ_API_KEY=...` to `.env` and restart the app.")
                else:
                    for lead in mailable_df.head(3).to_dict("records"):
                        with st.spinner(f"Personalizing for {lead['company']}..."):
                            line = generate_personalized_line(lead, groq_key)
                        try:
                            subj = render_template(subject_template, lead, line)
                            body = render_template(body_template, lead, line)
                        except KeyError as e:
                            st.error(f"Unknown placeholder in template: {e}")
                            break
                        with st.expander(f"{lead['company']} — {lead['email']}", expanded=True):
                            st.markdown(f"**Subject:** {subj}")
                            st.text(body)

        with send_col:
            total_minutes = (len(mailable_df) - 1) * interval_minutes
            st.caption(
                f"Sending {len(mailable_df)} emails, {interval_minutes} min apart, "
                f"takes ~{total_minutes // 60:.0f}h {total_minutes % 60:.0f}m."
            )
            confirm = st.checkbox("I understand this will send real emails to real people from tradyperch@gmail.com")
            if st.button("🚀 Start campaign", use_container_width=True, disabled=not confirm or bool(missing)):
                os.makedirs(CAMPAIGNS_DIR, exist_ok=True)
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                leads_csv_path = os.path.join(CAMPAIGNS_DIR, f"leads_{ts}.csv")
                body_path = os.path.join(CAMPAIGNS_DIR, f"body_{ts}.txt")
                log_path = os.path.join(CAMPAIGNS_DIR, f"log_{ts}.csv")

                mailable_df.to_csv(leads_csv_path, index=False)
                with open(body_path, "w", encoding="utf-8") as f:
                    f.write(body_template)

                cmd = [
                    sys.executable,
                    "send_campaign.py",
                    "--leads", leads_csv_path,
                    "--subject", subject_template,
                    "--body-file", body_path,
                    "--interval", str(int(interval_minutes * 60)),
                    "--log", log_path,
                ]
                proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                st.session_state["campaign_proc_pid"] = proc.pid
                st.session_state["campaign_log_path"] = log_path
                st.success(
                    f"Campaign started in the background (PID {proc.pid}). It keeps running even if "
                    "you close this tab, as long as this computer stays on and awake."
                )

if "campaign_log_path" in st.session_state:
    st.divider()
    st.subheader("📊 Campaign status")

    col_refresh, col_stop = st.columns(2)
    with col_refresh:
        if st.button("🔄 Refresh status", use_container_width=True):
            st.rerun()
    with col_stop:
        if st.session_state.get("campaign_proc_pid") and st.button("🛑 Stop campaign", use_container_width=True):
            try:
                os.kill(st.session_state["campaign_proc_pid"], signal.SIGTERM)
                st.warning("Stop signal sent — in-flight send will finish, then the campaign will halt.")
            except ProcessLookupError:
                st.info("That campaign process has already finished.")

    log_path = st.session_state["campaign_log_path"]
    if os.path.exists(log_path):
        log_df = pd.read_csv(log_path)
        sent = int((log_df["status"] == "sent").sum())
        failed = int((log_df["status"] == "failed").sum())
        st.write(f"Sent: {sent} · Failed: {failed} · Logged: {len(log_df)}")
        st.dataframe(log_df, use_container_width=True)
    else:
        st.info("No sends logged yet — the first email goes out right away, check back shortly.")
