# Google Sheets
# Josh White
# Last Edited: 12/30/2026
# Purpose: Reads and writes cells in a Google Sheet, using a Google service account.
# Notes: The key file comes from Google Cloud and never goes on GitHub. The sheet has to be shared with the account's
#   email as an editor.

import json
import os
import re

KEY_FILE = os.getenv("GOOGLE_KEY_FILE", "").strip() or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "google_key.json")
API = "https://sheets.googleapis.com/v4/spreadsheets"
_session = None


# Function: email
# Purpose: The purpose of this function is to get the email the sheet has to be shared with.
# Inputs: None
# Outputs: The email, or None if there's no key file
def email() -> str | None:
    try:
        with open(KEY_FILE) as f:
            return json.load(f).get("client_email")
    except (OSError, ValueError):
        return None


# Function: sheet_id
# Purpose: The purpose of this function is to pull the sheet's ID out of its link.
# Inputs: link
# Outputs: The ID, or None if it isn't a Google Sheets link
def sheet_id(link: str) -> str | None:
    m = re.search(r"docs\.google\.com/spreadsheets/d/([\w-]{20,})", link)
    return m[1] if m else None


# Function: session
# Purpose: The purpose of this function is to sign in to Google, and stay signed in.
# Inputs: None
# Outputs: The session to send requests with
def session():
    global _session
    if _session is None:
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2.service_account import Credentials
        _session = AuthorizedSession(Credentials.from_service_account_file(
            KEY_FILE, scopes=["https://www.googleapis.com/auth/spreadsheets"]))
    return _session


# Function: tabs
# Purpose: The purpose of this function is to list the tabs in a sheet.
# Inputs: sid
# Outputs: List of tab names
def tabs(sid: str) -> list[str]:
    r = session().get(f"{API}/{sid}", params={"fields": "sheets.properties.title"}, timeout=30)
    r.raise_for_status()
    return [s["properties"]["title"] for s in r.json().get("sheets", [])]


# Function: read
# Purpose: The purpose of this function is to read some ranges.
# Inputs: sid, ranges
# Outputs: List of rows for each range
def read(sid: str, ranges: list[str]) -> list[list[list]]:
    r = session().get(f"{API}/{sid}/values:batchGet", timeout=30,
                      params={"ranges": ranges, "valueRenderOption": "UNFORMATTED_VALUE"})
    r.raise_for_status()
    return [v.get("values", []) for v in r.json().get("valueRanges", [])]


# Function: write
# Purpose: The purpose of this function is to write to some cells, all in one request.
# Inputs: sid, cells (dictionary of range to a row of values)
# Outputs: None
def write(sid: str, cells: dict[str, list]):
    r = session().post(f"{API}/{sid}/values:batchUpdate", timeout=30, json={
        "valueInputOption": "RAW", "data": [{"range": k, "values": [v]} for k, v in cells.items()]})
    r.raise_for_status()
