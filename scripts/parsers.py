from __future__ import annotations

import hashlib
import re
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import feedparser
import requests
import urllib3
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-IN,en;q=0.9",
}

DATE_PATTERNS = [
    r"\b\d{4}-\d{2}-\d{2}\b",                                          # 2026-12-27
    r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b",                            # 27/12/2026, 27-12-2026, 27.12.2026
    r"\b\d{1,2}(?:st|nd|rd|th)?[-/\s]+[A-Za-z]{3,9}[-/\s,]+\d{2,4}\b", # 27 Dec 2026, 27-Dec-2026
    r"\b[A-Za-z]{3,9}\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{2,4}\b",        # Dec 27, 2026
]


def clean_text(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def make_item_id(source_id: str, url: str, title: str) -> str:
    key = f"{source_id}|{url.strip().lower()}|{title.strip().lower()[:100]}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


def find_date_string(text: str) -> str | None:
    for pattern in DATE_PATTERNS:
        match = re.search(pattern, text)
        if match:
            return match.group(0)
    return None


def parse_date_to_ist(raw: str | None, tz_name: str = "Asia/Kolkata") -> str | None:
    if not raw:
        return None
    tz = ZoneInfo(tz_name)
    text = clean_text(raw)

    # 1. Try RFC-2822 (common in RSS feeds)
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt.astimezone(tz).isoformat()
    except Exception:
        pass

    # 2. Try full ISO-8601 timestamp (e.g., 2026-12-27T14:30:00Z)
    try:
        if "T" in text or re.match(r"^\d{4}-\d{2}-\d{2}", text):
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=tz)
            return dt.astimezone(tz).isoformat()
    except Exception:
        pass

    # 3. Require a real date pattern (avoids treating table numbers like "1" as dates)
    candidate = find_date_string(text)
    if not candidate:
        return None

    dayfirst = not bool(re.match(r"^\d{4}-\d{2}-\d{2}", candidate))
    try:
        dt = date_parser.parse(candidate, dayfirst=dayfirst, fuzzy=True)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt.astimezone(tz).isoformat()
    except Exception:
        return None


def fetch_url(url: str, timeout: int = 18, verify_ssl: bool = True) -> requests.Response:
    resp = requests.get(url, headers=HEADERS, timeout=timeout, verify=verify_ssl)
    resp.raise_for_status()
    return resp


def fetch_rss_source(
    source: dict[str, Any], max_items: int, timeout: int, tz_name: str
) -> list[dict[str, Any]]:
    resp = fetch_url(source["url"], timeout=timeout, verify_ssl=source.get("verify_ssl", True))
    feed = feedparser.parse(resp.content)
    items: list[dict[str, Any]] = []

    for entry in feed.entries[:max_items]:
        title = clean_text(entry.get("title"))
        link = clean_text(entry.get("link")) or source["url"]
        if not title:
            continue

        raw_date = (
            entry.get("published")
            or entry.get("updated")
            or entry.get("pubDate")
            or ""
        )
        pub_iso = parse_date_to_ist(raw_date, tz_name)

        summary_raw = entry.get("summary") or entry.get("description") or ""
        summary = clean_text(BeautifulSoup(summary_raw, "lxml").get_text(" "))
        if len(summary) > 180:
            summary = summary[:177].rstrip() + "..."

        items.append(
            {
                "id": make_item_id(source["id"], link, title),
                "source_id": source["id"],
                "source_name": source["name"],
                "badge": source["short_badge"],
                "category": source.get("category", "institutional"),
                "title": title,
                "url": link,
                "summary": summary,
                "published_at": pub_iso,
            }
        )
    return items


def _parse_table_rows(
    soup: BeautifulSoup, source: dict[str, Any], max_items: int, tz_name: str
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    skip_labels = {"download", "view", "view document", "click here", "pdf"}

    for tr in soup.select("table tbody tr, table tr"):
        cols = [clean_text(td.get_text(" ")) for td in tr.find_all(["td", "th"])]
        if len(cols) < 2 or (tr.find("th") and not tr.find("td")):
            continue

        row_text = " ".join(cols)
        anchors = tr.find_all("a", href=True)
        link = urljoin(source["url"], anchors[0]["href"]) if anchors else source["url"]

        title = ""
        pub_iso = None
        for col in cols:
            if not pub_iso and len(col) <= 32:
                maybe_date = parse_date_to_ist(col, tz_name)
                if maybe_date:
                    pub_iso = maybe_date
                    continue
            if len(col) > len(title) and col.lower() not in skip_labels:
                title = col

        if not title and anchors:
            title = clean_text(anchors[0].get_text(" "))
        if not title or len(title) < 8:
            continue
        if not pub_iso:
            pub_iso = parse_date_to_ist(row_text, tz_name)

        items.append(
            {
                "id": make_item_id(source["id"], link, title),
                "source_id": source["id"],
                "source_name": source["name"],
                "badge": source["short_badge"],
                "category": "institutional",
                "title": title,
                "url": link,
                "summary": "",
                "published_at": pub_iso,
            }
        )
        if len(items) >= max_items:
            break
    return items


def _parse_google_sites(
    soup: BeautifulSoup, source: dict[str, Any], max_items: int, tz_name: str
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    for block in soup.select("p, li, div[role='listitem'], tr"):
        text = clean_text(block.get_text(" "))
        if len(text) < 18 or len(text) > 450:
            continue

        date_str = find_date_string(text)
        if not date_str:
            continue

        pub_iso = parse_date_to_ist(date_str, tz_name)
        anchor = block.find("a", href=True)
        link = urljoin(source["url"], anchor["href"]) if anchor else source["url"]
        title = clean_text(text.replace(date_str, "").strip(" -:|•"))
        if not title or len(title) < 12 or title.lower() in seen_titles:
            continue

        seen_titles.add(title.lower())
        items.append(
            {
                "id": make_item_id(source["id"], link, title),
                "source_id": source["id"],
                "source_name": source["name"],
                "badge": source["short_badge"],
                "category": "institutional",
                "title": title,
                "url": link,
                "summary": "",
                "published_at": pub_iso,
            }
        )
        if len(items) >= max_items:
            break
    return items


def _parse_dated_blocks(
    soup: BeautifulSoup, source: dict[str, Any], max_items: int, tz_name: str
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    keywords = [k.lower() for k in source.get("link_keywords", [".pdf", "notice", "notification"])]
    action_words = {
        "view",
        "view document",
        "download",
        "click here",
        "visit link",
        "pdf",
        "open",
        "details",
        "read more",
    }
    bad_phrases = ("copyright ©", "all rights reserved", "last updated:", "powered by")

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue

        link_text = clean_text(a.get_text(" "))
        link_lower = link_text.lower().strip(" .:|»>")
        href_lower = href.lower()

        is_action_link = link_lower in action_words
        matches_kw = any(k in href_lower or k in link_lower for k in keywords)
        if not (is_action_link or matches_kw):
            continue

        link = urljoin(source["url"], href)
        if link.rstrip("/") == source["url"].rstrip("/") and not is_action_link:
            continue

        # Walk up to 4 parent levels to find the tightest container holding title + date
        container = None
        fallback_container = None
        node = a.parent
        for _ in range(4):
            if node is None or getattr(node, "name", None) in {"body", "html", "[document]"}:
                break
            text = clean_text(node.get_text(" "))
            if len(text) > 450:
                break
            if len(text) >= 18:
                if fallback_container is None:
                    fallback_container = node
                if find_date_string(text):
                    container = node
                    break
            node = node.parent

        target = container or fallback_container
        if target is None:
            continue

        block_text = clean_text(target.get_text(" "))
        if any(bad in block_text.lower() for bad in bad_phrases):
            continue

        date_str = find_date_string(block_text)
        pub_iso = parse_date_to_ist(date_str, tz_name) if date_str else None

        # Exclude short action-link text (like "View") without harming words like "Review"
        parts: list[str] = []
        for s in target.find_all(string=True):
            if s.parent and s.parent.name in {"script", "style"}:
                continue
            parent_a = s.find_parent("a")
            if parent_a is not None:
                pa_text = clean_text(parent_a.get_text(" ")).lower().strip(" .:|»>")
                if pa_text in action_words:
                    continue
            parts.append(str(s))

        title = clean_text(" ".join(parts))
        if date_str:
            title = title.replace(date_str, "", 1)
        title = clean_text(title).strip(" -:|•»·")

        if len(title) < 10:
            continue
        dedupe_key = (title.lower(), link.lower())
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

        items.append(
            {
                "id": make_item_id(source["id"], link, title),
                "source_id": source["id"],
                "source_name": source["name"],
                "badge": source["short_badge"],
                "category": "institutional",
                "title": title,
                "url": link,
                "summary": "",
                "published_at": pub_iso,
            }
        )
        if len(items) >= max_items:
            break
    return items


def _parse_custom_selectors(
    soup: BeautifulSoup, source: dict[str, Any], max_items: int, tz_name: str
) -> list[dict[str, Any]]:
    sel = source.get("selectors", {})
    items: list[dict[str, Any]] = []

    for row in soup.select(sel.get("row", "li")):
        t_el = row.select_one(sel["title"]) if sel.get("title") else row
        a_el = row.select_one(sel["link"]) if sel.get("link") else row.find("a", href=True)
        d_el = row.select_one(sel["date"]) if sel.get("date") else None

        title = clean_text(t_el.get_text(" ")) if t_el else ""
        if not title or len(title) < 8:
            continue
        href = a_el.get("href") if a_el and a_el.has_attr("href") else ""
        link = urljoin(source["url"], href) if href else source["url"]
        pub_iso = parse_date_to_ist(d_el.get_text(" ") if d_el else row.get_text(" "), tz_name)

        items.append(
            {
                "id": make_item_id(source["id"], link, title),
                "source_id": source["id"],
                "source_name": source["name"],
                "badge": source["short_badge"],
                "category": "institutional",
                "title": title,
                "url": link,
                "summary": "",
                "published_at": pub_iso,
            }
        )
        if len(items) >= max_items:
            break
    return items


def _parse_generic_links(
    soup: BeautifulSoup, source: dict[str, Any], max_items: int, tz_name: str
) -> list[dict[str, Any]]:
    keywords = [k.lower() for k in source.get("link_keywords", [".pdf", "notice", "notification"])]
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        title = clean_text(a.get_text(" "))
        if len(title) < 14 or title.lower() in seen:
            continue

        combined = f"{href} {title}".lower()
        if keywords and not any(k in combined for k in keywords):
            continue

        link = urljoin(source["url"], href)
        parent_text = clean_text(a.parent.get_text(" ")) if a.parent else title
        pub_iso = parse_date_to_ist(parent_text, tz_name)

        seen.add(title.lower())
        items.append(
            {
                "id": make_item_id(source["id"], link, title),
                "source_id": source["id"],
                "source_name": source["name"],
                "badge": source["short_badge"],
                "category": "institutional",
                "title": title,
                "url": link,
                "summary": "",
                "published_at": pub_iso,
            }
        )
        if len(items) >= max_items:
            break
    return items


def fetch_html_source(
    source: dict[str, Any], max_items: int, timeout: int, tz_name: str
) -> list[dict[str, Any]]:
    resp = fetch_url(source["url"], timeout=timeout, verify_ssl=source.get("verify_ssl", True))
    soup = BeautifulSoup(resp.content, "lxml")

    mode = source.get("mode", "generic_links")
    if mode == "selectors" and source.get("selectors"):
        items = _parse_custom_selectors(soup, source, max_items, tz_name)
    elif mode == "table":
        items = _parse_table_rows(soup, source, max_items, tz_name)
    elif mode == "google_sites":
        items = _parse_google_sites(soup, source, max_items, tz_name)
    elif mode == "dated_blocks":
        items = _parse_dated_blocks(soup, source, max_items, tz_name)
    else:
        items = _parse_generic_links(soup, source, max_items, tz_name)

    if not items and mode != "generic_links":
        items = _parse_generic_links(soup, source, max_items, tz_name)
    return items


def fetch_source(
    source: dict[str, Any], max_items: int, timeout: int, tz_name: str
) -> list[dict[str, Any]]:
    if source.get("type") == "rss":
        return fetch_rss_source(source, max_items, timeout, tz_name)
    return fetch_html_source(source, max_items, timeout, tz_name)
