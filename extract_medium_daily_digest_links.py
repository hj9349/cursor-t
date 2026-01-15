#!/usr/bin/env python3
"""
Extract links from Gmail messages that match a query (default: Medium Daily Digest).

Prereqs:
  - Enable Gmail API in Google Cloud Console
  - Create OAuth "Desktop app" credentials and download as credentials.json

Usage:
  python3 extract_medium_daily_digest_links.py --max-results 50 --output links.txt
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Optional

import requests
from bs4 import BeautifulSoup
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build


SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


URL_RE = re.compile(r"https?://[^\s<>\"]+")


def _urlsafe_b64decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data.encode("utf-8"))


def _strip_url_punct(url: str) -> str:
    # Common trailing punctuation when URLs appear in text
    return url.strip().rstrip(").,;:!?]}'\">")


def extract_urls_from_text(text: str) -> list[str]:
    urls: list[str] = []
    for m in URL_RE.finditer(text or ""):
        u = _strip_url_punct(m.group(0))
        if u:
            urls.append(u)
    return urls


def extract_urls_from_html(html: str) -> list[str]:
    urls: list[str] = []
    soup = BeautifulSoup(html or "", "html.parser")
    for a in soup.find_all("a"):
        href = a.get("href")
        if href and isinstance(href, str) and href.startswith(("http://", "https://")):
            urls.append(_strip_url_punct(href))
    # Also catch raw URLs that appear outside hrefs
    urls.extend(extract_urls_from_text(soup.get_text("\n")))
    return urls


def is_mediumish(url: str) -> bool:
    # Medium article URLs can be on medium.com, link.medium.com, or other subdomains.
    host = re.sub(r"^https?://", "", url).split("/", 1)[0].lower()
    return host.endswith("medium.com") or host.endswith("link.medium.com")


def resolve_redirect(url: str, timeout_s: int = 10) -> str:
    try:
        # HEAD is sometimes blocked; fall back to GET (streamed).
        r = requests.head(url, allow_redirects=True, timeout=timeout_s)
        final_url = r.url
        if final_url and final_url != url:
            return final_url
        r = requests.get(
            url,
            allow_redirects=True,
            timeout=timeout_s,
            headers={"User-Agent": "link-extractor/1.0"},
            stream=True,
        )
        return r.url or url
    except Exception:
        return url


def _iter_parts(payload: dict) -> Iterator[dict]:
    stack = [payload]
    while stack:
        p = stack.pop()
        yield p
        for child in p.get("parts", []) or []:
            stack.append(child)


def get_message_bodies(message: dict) -> tuple[list[str], list[str]]:
    """Return (html_bodies, text_bodies)."""
    htmls: list[str] = []
    texts: list[str] = []
    payload = message.get("payload") or {}
    for part in _iter_parts(payload):
        mime = (part.get("mimeType") or "").lower()
        body = part.get("body") or {}
        data = body.get("data")
        if not data:
            continue
        try:
            decoded = _urlsafe_b64decode(data).decode("utf-8", errors="replace")
        except Exception:
            continue
        if mime == "text/html":
            htmls.append(decoded)
        elif mime == "text/plain":
            texts.append(decoded)
    return htmls, texts


def get_header(message: dict, name: str) -> Optional[str]:
    headers = ((message.get("payload") or {}).get("headers") or [])
    lname = name.lower()
    for h in headers:
        if (h.get("name") or "").lower() == lname:
            return h.get("value")
    return None


@dataclass(frozen=True)
class LinkRow:
    message_id: str
    thread_id: str
    internal_date_ms: int
    subject: str
    url: str

    @property
    def date_iso(self) -> str:
        dt = datetime.fromtimestamp(self.internal_date_ms / 1000, tz=timezone.utc)
        return dt.isoformat()


def load_creds(credentials_path: Path, token_path: Path) -> Credentials:
    creds: Optional[Credentials] = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), SCOPES)
            creds = flow.run_local_server(port=0)
        token_path.write_text(creds.to_json(), encoding="utf-8")
    return creds


def iter_message_metadatas(service, user_id: str, query: str, max_results: int) -> Iterator[dict]:
    fetched = 0
    page_token = None
    while True:
        batch_size = min(500, max_results - fetched) if max_results else 500
        if batch_size <= 0 and max_results:
            return
        resp = (
            service.users()
            .messages()
            .list(userId=user_id, q=query, maxResults=batch_size, pageToken=page_token)
            .execute()
        )
        for m in resp.get("messages", []) or []:
            yield m
            fetched += 1
            if max_results and fetched >= max_results:
                return
        page_token = resp.get("nextPageToken")
        if not page_token:
            return


def main() -> int:
    p = argparse.ArgumentParser(description="Extract links from Gmail messages (Medium Daily Digest).")
    p.add_argument(
        "--query",
        default='subject:"Medium Daily Digest"',
        help='Gmail search query (default: subject:"Medium Daily Digest")',
    )
    p.add_argument("--max-results", type=int, default=50, help="Max messages to scan (0 = no limit)")
    p.add_argument("--credentials", default="credentials.json", help="Path to OAuth client credentials JSON")
    p.add_argument("--token", default="token.json", help="Path to OAuth token cache JSON")
    p.add_argument("--output", default="", help="Write output to file (txt|json|csv). Default prints to stdout.")
    p.add_argument(
        "--only-medium",
        action="store_true",
        help="Keep only medium.com/link.medium.com links",
    )
    p.add_argument(
        "--resolve-redirects",
        action="store_true",
        help="Resolve redirects (useful for link.medium.com tracking links)",
    )
    args = p.parse_args()

    cred_path = Path(args.credentials)
    token_path = Path(args.token)
    if not cred_path.exists():
        print(
            f"Missing {cred_path}. Download OAuth client credentials as credentials.json (Gmail API enabled).",
            file=sys.stderr,
        )
        return 2

    creds = load_creds(cred_path, token_path)
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)

    max_results = args.max_results if args.max_results > 0 else 0
    links_ordered: dict[str, None] = {}
    rows: list[LinkRow] = []

    for meta in iter_message_metadatas(service, "me", args.query, max_results):
        msg_id = meta.get("id")
        if not msg_id:
            continue
        msg = service.users().messages().get(userId="me", id=msg_id, format="full").execute()
        thread_id = msg.get("threadId", "")
        internal_date_ms = int(msg.get("internalDate") or "0")
        subject = get_header(msg, "Subject") or ""

        htmls, texts = get_message_bodies(msg)
        urls: list[str] = []
        for h in htmls:
            urls.extend(extract_urls_from_html(h))
        for t in texts:
            urls.extend(extract_urls_from_text(t))

        for u in urls:
            if args.only_medium and not is_mediumish(u):
                continue
            if args.resolve_redirects and is_mediumish(u):
                u = resolve_redirect(u)
            if u not in links_ordered:
                links_ordered[u] = None
            rows.append(
                LinkRow(
                    message_id=msg_id,
                    thread_id=thread_id,
                    internal_date_ms=internal_date_ms,
                    subject=subject,
                    url=u,
                )
            )

    unique_urls = list(links_ordered.keys())

    if not args.output:
        for u in unique_urls:
            print(u)
        return 0

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ext = out_path.suffix.lower()

    if ext in (".txt", ""):
        out_path.write_text("\n".join(unique_urls) + ("\n" if unique_urls else ""), encoding="utf-8")
        return 0

    if ext == ".json":
        out_path.write_text(json.dumps(unique_urls, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    if ext == ".csv":
        with out_path.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["message_id", "thread_id", "date_utc", "subject", "url"])
            for r in rows:
                w.writerow([r.message_id, r.thread_id, r.date_iso, r.subject, r.url])
        return 0

    print(f"Unsupported output extension: {ext} (use .txt, .json, or .csv)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

