"""Send a personalized cold-email campaign, one email every N seconds.

Runs as a standalone process (launched by the dashboard) so a long campaign
keeps going independently of the Streamlit UI:

    python send_campaign.py --leads leads.csv --subject "Quick idea for {company}" \
        --body-file body.txt --interval 300 --log log.csv

Safe to stop and re-run: already-sent addresses (per the log CSV) are skipped.
"""

import argparse
import csv
import os
import sys
import time
from datetime import datetime, timezone

import pandas as pd
from dotenv import load_dotenv

from email_sender import send_email
from email_template import render_template
from personalizer import generate_personalized_line

load_dotenv()

LOG_COLUMNS = ["timestamp", "email", "company", "status", "error", "personalized_line"]


def load_sent_emails(log_path):
    if not os.path.exists(log_path):
        return set()
    df = pd.read_csv(log_path)
    if "email" not in df.columns or "status" not in df.columns:
        return set()
    return set(df[df["status"] == "sent"]["email"].dropna())


def append_log(log_path, row):
    file_exists = os.path.exists(log_path)
    with open(log_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=LOG_COLUMNS)
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--leads", required=True, help="CSV of leads (must include an 'email' column)")
    parser.add_argument("--subject", required=True, help="Subject template")
    parser.add_argument("--body-file", required=True, help="Path to a text file with the body template")
    parser.add_argument("--interval", type=int, default=300, help="Seconds between sends")
    parser.add_argument("--log", default=None, help="Path to the campaign log CSV")
    args = parser.parse_args()

    gmail_address = os.getenv("GMAIL_ADDRESS")
    gmail_app_password = os.getenv("GMAIL_APP_PASSWORD")
    groq_api_key = os.getenv("GROQ_API_KEY")

    if not gmail_address or not gmail_app_password:
        print("Missing GMAIL_ADDRESS / GMAIL_APP_PASSWORD in .env", file=sys.stderr)
        sys.exit(1)

    leads_df = pd.read_csv(args.leads, dtype=str).fillna("")
    leads_df = leads_df[leads_df["email"].str.strip() != ""]
    leads_df = leads_df.drop_duplicates(subset="email")

    with open(args.body_file, "r", encoding="utf-8") as f:
        body_template = f.read()

    log_path = args.log or os.path.splitext(args.leads)[0] + "_log.csv"
    already_sent = load_sent_emails(log_path)

    leads = leads_df.to_dict("records")
    total = len(leads)
    print(f"Loaded {total} leads. {len(already_sent)} already sent previously.")

    for i, lead in enumerate(leads, start=1):
        email = lead["email"].strip()
        if email in already_sent:
            print(f"[{i}/{total}] Skipping {email} (already sent)")
            continue

        print(f"[{i}/{total}] Personalizing for {email} ({lead.get('company', '')})...")
        personalized_line = generate_personalized_line(lead, groq_api_key)

        row = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "email": email,
            "company": lead.get("company", ""),
            "status": "",
            "error": "",
            "personalized_line": personalized_line,
        }
        try:
            subject = render_template(args.subject, lead, personalized_line)
            body = render_template(body_template, lead, personalized_line)
            send_email(gmail_address, gmail_app_password, email, subject, body)
            row["status"] = "sent"
            print(f"[{i}/{total}] Sent to {email}")
        except Exception as exc:
            row["status"] = "failed"
            row["error"] = str(exc)
            print(f"[{i}/{total}] FAILED to send to {email}: {exc}", file=sys.stderr)

        append_log(log_path, row)

        if i < total:
            print(f"Waiting {args.interval}s before next send...")
            time.sleep(args.interval)

    print("Campaign finished.")


if __name__ == "__main__":
    main()
