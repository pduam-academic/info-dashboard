from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config" / "sources.json"
DATA_DIR = ROOT / "data"
SCRIPTS_DIR = ROOT / "scripts"

DEFAULT_ALERT_KEYWORDS = (
    "exam, revised, deadline, extension, last date, programme, "
    "result, postponed, cancelled, holiday, FYUGP, Samarth"
)

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from parsers import fetch_source  # noqa: E402

st.set_page_config(
    page_title="Info & Notice Dashboard",
    page_icon="📰",
    layout="wide",
)


# -------------------- Data Helpers --------------------
def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


@st.cache_data(ttl=60)
def load_config() -> dict[str, Any]:
    return load_json(CONFIG_PATH, {})


@st.cache_data(ttl=60)
def load_saved_snapshot() -> dict[str, Any]:
    notices_data = load_json(DATA_DIR / "notices.json", {})
    news_data = load_json(DATA_DIR / "news.json", {})
    status_data = load_json(DATA_DIR / "status.json", {})
    return {
        "mode": "Saved snapshot (data/*.json)",
        "updated_at": status_data.get("updated_at")
        or notices_data.get("updated_at")
        or news_data.get("updated_at"),
        "notices": notices_data.get("items", []),
        "news": news_data.get("items", []),
        "categories": news_data.get("categories", []),
        "sources": status_data.get("sources", {}),
    }


def parse_iso(raw: str | None, tz: ZoneInfo) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt.astimezone(tz)
    except Exception:
        return None


def format_ist(raw: str | None, tz: ZoneInfo, hide_midnight: bool = False) -> str:
    dt = parse_iso(raw, tz)
    if not dt:
        return ""
    now = datetime.now(tz)
    is_midnight = dt.hour == 0 and dt.minute == 0
    if dt.date() == now.date():
        return (
            "Today"
            if (hide_midnight and is_midnight)
            else f"Today · {dt.strftime('%I:%M %p').lstrip('0')}"
        )
    if dt.date() == (now - timedelta(days=1)).date():
        return (
            "Yesterday"
            if (hide_midnight and is_midnight)
            else f"Yesterday · {dt.strftime('%I:%M %p').lstrip('0')}"
        )
    return dt.strftime("%d %b %Y")


def freshness_tag(item: dict[str, Any], tz: ZoneInfo) -> str:
    today = datetime.now(tz).date()
    eff = parse_iso(item.get("published_at") or item.get("effective_date"), tz)
    if eff and eff.date() == today:
        return "Today"
    seen = parse_iso(item.get("first_seen_at"), tz)
    if seen and seen.date() == today:
        return "New"
    return ""


def parse_keywords(raw: str) -> list[str]:
    seen: set[str] = set()
    keywords: list[str] = []
    for part in raw.split(","):
        kw = part.strip()
        low = kw.lower()
        if kw and low not in seen:
            seen.add(low)
            keywords.append(kw)
    return keywords


def find_alert_hits(item: dict[str, Any], keywords: list[str]) -> list[str]:
    if not keywords:
        return []
    text = f"{item.get('title') or ''} {item.get('summary') or ''}"
    hits: list[str] = []
    for kw in keywords:
        # Prefix word-boundary match so "exam" matches "Exam" and "Examination"
        if re.search(rf"\b{re.escape(kw)}", text, re.IGNORECASE):
            hits.append(kw)
    return hits


def item_sort_key(item: dict[str, Any]) -> str:
    return (
        item.get("effective_date")
        or item.get("published_at")
        or item.get("first_seen_at")
        or ""
    )


# -------------------- Markdown Safety Helpers --------------------
def escape_badge(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).replace("[", "(").replace("]", ")").strip()


def escape_md_text(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    for ch in ("\\", "[", "]", "$", "*", "_", "`"):
        cleaned = cleaned.replace(ch, f"\\{ch}")
    return cleaned


def safe_md_url(url: str | None) -> str:
    raw = str(url or "").strip()
    if not re.match(r"^https?://", raw, re.IGNORECASE):
        return ""
    return raw.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def notice_badge_color(source_id: str) -> str:
    palette = {
        "gu_exam": "violet",
        "gu_general": "blue",
        "ugc_notices": "orange",
    }
    return palette.get(source_id, "blue")


def render_item_card(
    item: dict[str, Any],
    tz: ZoneInfo,
    keywords: list[str],
    *,
    is_notice: bool,
    cat_labels: dict[str, str],
    show_summary: bool = False,
) -> None:
    badge_text = escape_badge(item.get("badge") or item.get("source_name") or "Source")
    badge_color = notice_badge_color(item.get("source_id", "")) if is_notice else "gray"
    badges = [f":{badge_color}-badge[{badge_text}]"]

    if not is_notice:
        cat_id = item.get("category", "")
        if cat_id in cat_labels:
            badges.append(f":blue-badge[{escape_badge(cat_labels[cat_id])}]")

    fresh = freshness_tag(item, tz)
    if fresh == "Today":
        badges.append(":green-badge[Today]")
    elif fresh == "New":
        badges.append(":blue-badge[New]")

    hits = find_alert_hits(item, keywords)
    if hits:
        badges.append(f":red-badge[{escape_badge('Alert · ' + hits[0])}]")

    date_str = format_ist(
        item.get("published_at") or item.get("effective_date") or item.get("first_seen_at"),
        tz,
        hide_midnight=True,
    )
    meta_line = " ".join(badges)
    if date_str:
        meta_line += f"  :gray[· {escape_md_text(date_str)}]"

    title = item.get("title") or "Untitled"
    url = safe_md_url(item.get("url"))
    escaped_title = escape_md_text(title)
    title_line = f"**[{escaped_title}]({url})**" if url else f"**{escaped_title}**"

    with st.container(border=True):
        st.markdown(f"{meta_line}  \n{title_line}")
        if show_summary and not is_notice:
            summary = re.sub(r"\s+", " ", str(item.get("summary") or "")).strip()
            if summary:
                if len(summary) > 150:
                    summary = summary[:147].rstrip() + "..."
                st.caption(summary)


# -------------------- Live Fetcher --------------------
def fetch_live_snapshot(cfg: dict[str, Any], saved: dict[str, Any], tz_name: str) -> dict[str, Any]:
    tz = ZoneInfo(tz_name)
    now_iso = datetime.now(tz).isoformat(timespec="seconds")
    settings = cfg.get("settings", {})
    timeout = settings.get("request_timeout_sec", 18)

    prev_items = saved.get("notices", []) + saved.get("news", [])
    prev_by_id = {item["id"]: item for item in prev_items if "id" in item}
    prev_by_source: dict[str, list[dict[str, Any]]] = {}
    for item in prev_items:
        prev_by_source.setdefault(item.get("source_id", ""), []).append(item)

    all_defs = [("notice", src) for src in cfg.get("institutions", [])] + [
        ("news", src) for src in cfg.get("news", [])
    ]

    notices: list[dict[str, Any]] = []
    news: list[dict[str, Any]] = []
    statuses: dict[str, dict[str, Any]] = {}

    progress = st.progress(0, text="Starting live fetch...")
    total = max(len(all_defs), 1)

    for idx, (kind, src) in enumerate(all_defs, start=1):
        sid = src["id"]
        max_items = (
            settings.get("max_items_per_notice_source", 15)
            if kind == "notice"
            else settings.get("max_items_per_news_source", 18)
        )
        progress.progress(idx / total, text=f"Checking {src['name']} ({idx}/{total})...")

        if not src.get("enabled", True):
            statuses[sid] = {
                "id": sid,
                "name": src["name"],
                "badge": src["short_badge"],
                "group": src.get("category", "institutional"),
                "url": src["url"],
                "status": "paused",
                "item_count": 0,
                "last_success_at": saved.get("sources", {}).get(sid, {}).get("last_success_at"),
                "error": None,
            }
            continue

        try:
            fetched = fetch_source(src, max_items=max_items, timeout=timeout, tz_name=tz_name)
            if not fetched and prev_by_source.get(sid):
                raise RuntimeError("Zero items parsed; kept saved snapshot")

            for item in fetched:
                old = prev_by_id.get(item["id"])
                item["first_seen_at"] = (
                    old["first_seen_at"] if old and old.get("first_seen_at") else now_iso
                )
                item["effective_date"] = item["published_at"] or item["first_seen_at"]

            if kind == "notice":
                notices.extend(fetched)
            else:
                news.extend(fetched)

            statuses[sid] = {
                "id": sid,
                "name": src["name"],
                "badge": src["short_badge"],
                "group": src.get("category", "institutional"),
                "url": src["url"],
                "status": "ok" if fetched else "empty",
                "item_count": len(fetched),
                "last_success_at": now_iso,
                "error": None,
            }
        except Exception as exc:
            fallback = prev_by_source.get(sid, [])
            if kind == "notice":
                notices.extend(fallback)
            else:
                news.extend(fallback)

            statuses[sid] = {
                "id": sid,
                "name": src["name"],
                "badge": src["short_badge"],
                "group": src.get("category", "institutional"),
                "url": src["url"],
                "status": "degraded",
                "item_count": len(fallback),
                "last_success_at": saved.get("sources", {}).get(sid, {}).get("last_success_at"),
                "error": str(exc)[:180],
            }

    progress.empty()

    notices.sort(key=item_sort_key, reverse=True)
    news.sort(key=item_sort_key, reverse=True)

    return {
        "mode": "Live preview (session only)",
        "updated_at": now_iso,
        "notices": notices,
        "news": news,
        "categories": cfg.get("categories", []),
        "sources": statuses,
    }


# -------------------- Filtering & Table Conversion --------------------
def filter_items(
    items: list[dict[str, Any]],
    search_q: str,
    source_id: str,
    date_range: str,
    tz: ZoneInfo,
    keywords: list[str],
    alerts_only: bool,
) -> list[dict[str, Any]]:
    q = search_q.strip().lower()
    now = datetime.now(tz)
    out: list[dict[str, Any]] = []

    for item in items:
        if source_id != "all" and item.get("source_id") != source_id:
            continue
        if q:
            haystack = " ".join(
                str(item.get(k) or "") for k in ("title", "summary", "source_name", "badge")
            ).lower()
            if q not in haystack:
                continue
        if alerts_only and not find_alert_hits(item, keywords):
            continue
        if date_range != "All":
            if date_range == "Today / New":
                if freshness_tag(item, tz) not in {"Today", "New"}:
                    continue
            else:
                dt = parse_iso(
                    item.get("effective_date")
                    or item.get("published_at")
                    or item.get("first_seen_at"),
                    tz,
                )
                if not dt:
                    continue
                if date_range == "Today" and dt.date() != now.date():
                    continue
                if date_range == "7 Days" and (now - dt).total_seconds() > 7 * 86400:
                    continue
        out.append(item)
    return out


def items_to_df(
    items: list[dict[str, Any]],
    tz: ZoneInfo,
    keywords: list[str],
    include_news_fields: bool,
    cat_labels: dict[str, str],
) -> pd.DataFrame:
    rows = []
    for item in items:
        hits = find_alert_hits(item, keywords)
        row: dict[str, Any] = {
            "Badge": item.get("badge") or item.get("source_name") or "",
            "Tag": freshness_tag(item, tz),
            "Alert": ", ".join(hits[:2]),
            "Date (IST)": format_ist(
                item.get("published_at") or item.get("effective_date") or item.get("first_seen_at"),
                tz,
                hide_midnight=True,
            ),
            "Title": item.get("title") or "Untitled",
            "Link": item.get("url") or "",
        }
        if include_news_fields:
            cat_id = item.get("category", "")
            row["Category"] = cat_labels.get(cat_id, cat_id)
            row["Summary"] = item.get("summary") or ""
        rows.append(row)
    return pd.DataFrame(rows)


# -------------------- Load Config & Saved Snapshot --------------------
cfg = load_config()
tz_name = cfg.get("settings", {}).get("timezone", "Asia/Kolkata")
tz = ZoneInfo(tz_name)
saved_snapshot = load_saved_snapshot()

# -------------------- Sidebar Controls --------------------
with st.sidebar:
    st.header("Scan Controls")

    if st.button("Reload saved JSON", width="stretch"):
        load_config.clear()
        load_saved_snapshot.clear()
        st.session_state.pop("live_snapshot", None)
        st.rerun()

    if st.button("Fetch live now (preview)", type="primary", width="stretch"):
        if cfg:
            st.session_state["live_snapshot"] = fetch_live_snapshot(cfg, saved_snapshot, tz_name)
        else:
            st.error("Could not load config/sources.json.")

    if "live_snapshot" in st.session_state:
        if st.button("Back to saved snapshot", width="stretch"):
            st.session_state.pop("live_snapshot", None)
            st.rerun()
        st.caption("Live fetch stays in this session; Cloudflare Pages is unchanged.")

    st.divider()
    search_q = st.text_input("Search keyword", placeholder="exam, UGC, Assam...")
    date_range = st.selectbox(
        "Date window",
        options=["All", "7 Days", "Today / New", "Today"],
        index=0,
    )

    active_preview = st.session_state.get("live_snapshot", saved_snapshot)
    source_options = {"all": "All sources"}
    for sid, meta in active_preview.get("sources", {}).items():
        if meta.get("status") != "paused":
            source_options[sid] = meta.get("name", sid)

    selected_source = st.selectbox(
        "Source filter",
        options=list(source_options.keys()),
        format_func=lambda k: source_options.get(k, k),
    )

    st.divider()
    st.subheader("Keyword Alerts")
    raw_keywords = st.text_input(
        "Highlight words (comma-separated)",
        value=DEFAULT_ALERT_KEYWORDS,
        help="Items matching any word get a red Alert badge and appear in the top alert box.",
    )
    alert_keywords = parse_keywords(raw_keywords)
    alerts_only = st.toggle("Show alerts only", value=False)

    st.divider()
    st.subheader("Display Options")
    show_summaries = st.toggle("Show news summaries on cards", value=False)
    card_limit = st.selectbox(
        "Cards per column",
        options=[10, 15, 25, 50],
        index=1,
    )

# -------------------- Resolve Active Dataset --------------------
snapshot = st.session_state.get("live_snapshot", saved_snapshot)
categories = snapshot.get("categories") or cfg.get("categories", [])
cat_labels = {c["id"]: c["label"] for c in categories if "id" in c and "label" in c}
sources_map = snapshot.get("sources", {})

filtered_notices = filter_items(
    snapshot.get("notices", []), search_q, selected_source, date_range, tz, alert_keywords, alerts_only
)
filtered_news = filter_items(
    snapshot.get("news", []), search_q, selected_source, date_range, tz, alert_keywords, alerts_only
)

all_filtered = filtered_notices + filtered_news
notice_ids = {item.get("id") for item in filtered_notices}
alert_matches = sorted(
    [item for item in all_filtered if find_alert_hits(item, alert_keywords)],
    key=item_sort_key,
    reverse=True,
)
today_new_count = sum(1 for item in all_filtered if freshness_tag(item, tz) in {"Today", "New"})
active_sources = [s for s in sources_map.values() if s.get("status") != "paused"]
degraded_count = sum(1 for s in active_sources if s.get("status") == "degraded")

# -------------------- Compact Header & KPI Strip --------------------
st.title("Info & Notice Dashboard")
updated_label = format_ist(snapshot.get("updated_at"), tz) or "Unknown"
st.caption(f"**{snapshot['mode']}** · Last updated: **{updated_label} IST**")

m1, m2, m3, m4 = st.columns(4)
m1.metric("Today / New", today_new_count)
m2.metric("Keyword Alerts", len(alert_matches))
m3.metric("Official Notices", len(filtered_notices))
m4.metric(
    "Sources Live",
    f"{len(active_sources) - degraded_count}/{len(active_sources)}",
    delta=f"{degraded_count} degraded" if degraded_count else None,
    delta_color="inverse" if degraded_count else "normal",
)

# -------------------- Direct Assam Portals --------------------
direct_portals = [
    p
    for p in cfg.get("direct_portals", [])
    if isinstance(p, dict)
    and re.match(r"^https?://", str(p.get("url") or "").strip(), re.IGNORECASE)
]
if direct_portals:
    with st.expander(f"Assam Portals — Direct Links ({len(direct_portals)})", expanded=False):
        with st.container(horizontal=True):
            for portal in direct_portals:
                label = str(portal.get("label") or portal.get("id") or "Portal").strip()
                group = str(portal.get("group") or "").strip()
                st.link_button(
                    f"{label} ↗",
                    str(portal["url"]).strip(),
                    help=(
                        f"{group} · Opens official portal in a new tab"
                        if group
                        else "Opens official portal in a new tab"
                    ),
                )

# -------------------- Main Tabs --------------------
tab_scan, tab_notices, tab_news, tab_analytics, tab_health = st.tabs(
    ["Daily Scan", "Notices Table", "News Table", "Analytics", "Health & Tester"]
)

with tab_scan:
    # Compact Keyword Alert Strip (only shown when matches exist)
    if alert_matches:
        preview_alerts = alert_matches[:6]
        with st.expander(
            f"Keyword Alerts ({len(alert_matches)} matches)",
            expanded=(len(alert_matches) <= 6),
        ):
            for item in preview_alerts:
                render_item_card(
                    item,
                    tz,
                    alert_keywords,
                    is_notice=(item.get("id") in notice_ids),
                    cat_labels=cat_labels,
                    show_summary=False,
                )
            if len(alert_matches) > len(preview_alerts):
                st.caption(
                    f"Showing the {len(preview_alerts)} newest alert matches. Turn on **Show alerts only** in the sidebar to see all {len(alert_matches)}."
                )

    left_col, right_col = st.columns([1.05, 1.25], gap="medium")

    with left_col:
        st.subheader("Official Notices")
        inst_sources = [
            (sid, meta.get("badge") or meta.get("name", sid))
            for sid, meta in sources_map.items()
            if meta.get("group") == "institutional" and meta.get("status") != "paused"
        ]
        inst_options = ["all"] + [sid for sid, _ in inst_sources]
        inst_labels = {"all": f"All ({len(filtered_notices)})"}
        for sid, label in inst_sources:
            count = sum(1 for item in filtered_notices if item.get("source_id") == sid)
            inst_labels[sid] = f"{label} ({count})"

        picked_inst = st.pills(
            "Filter notices",
            options=inst_options,
            format_func=lambda k: inst_labels.get(k, k),
            default="all",
            selection_mode="single",
            label_visibility="collapsed",
        )
        if not picked_inst:
            picked_inst = "all"

        visible_notices = (
            filtered_notices
            if picked_inst == "all"
            else [item for item in filtered_notices if item.get("source_id") == picked_inst]
        )

        with st.container(height=500, border=False):
            if not visible_notices:
                st.info("No official notices match your current filters.")
            else:
                for item in visible_notices[:card_limit]:
                    render_item_card(
                        item,
                        tz,
                        alert_keywords,
                        is_notice=True,
                        cat_labels=cat_labels,
                    )
                if len(visible_notices) > card_limit:
                    st.caption(
                        f"Showing {card_limit} of {len(visible_notices)} notices. Increase **Cards per column** in the sidebar to view more."
                    )

    with right_col:
        st.subheader("Latest News")
        cat_ids = ["all"] + [c["id"] for c in categories if "id" in c]
        cat_pill_labels = {"all": f"All ({len(filtered_news)})"}
        for c in categories:
            cid = c.get("id")
            if cid:
                count = sum(1 for item in filtered_news if item.get("category") == cid)
                cat_pill_labels[cid] = f"{c.get('label', cid)} ({count})"

        picked_cat = st.pills(
            "Filter news category",
            options=cat_ids,
            format_func=lambda k: cat_pill_labels.get(k, k),
            default="all",
            selection_mode="single",
            label_visibility="collapsed",
        )
        if not picked_cat:
            picked_cat = "all"

        visible_news_cards = (
            filtered_news
            if picked_cat == "all"
            else [item for item in filtered_news if item.get("category") == picked_cat]
        )

        with st.container(height=500, border=False):
            if not visible_news_cards:
                st.info("No news items match your current filters.")
            else:
                for item in visible_news_cards[:card_limit]:
                    render_item_card(
                        item,
                        tz,
                        alert_keywords,
                        is_notice=False,
                        cat_labels=cat_labels,
                        show_summary=show_summaries,
                    )
                if len(visible_news_cards) > card_limit:
                    st.caption(
                        f"Showing {card_limit} of {len(visible_news_cards)} news items. Increase **Cards per column** in the sidebar to view more."
                    )

with tab_notices:
    if not filtered_notices:
        st.info("No notices match your current filters.")
    else:
        df_notices = items_to_df(filtered_notices, tz, alert_keywords, False, cat_labels)
        st.dataframe(
            df_notices,
            width="stretch",
            hide_index=True,
            column_config={
                "Badge": st.column_config.TextColumn("Source", width="small"),
                "Tag": st.column_config.TextColumn("Fresh", width="small"),
                "Alert": st.column_config.TextColumn("Alert", width="small"),
                "Date (IST)": st.column_config.TextColumn("Date (IST)", width="small"),
                "Title": st.column_config.TextColumn("Notice Title", width="large"),
                "Link": st.column_config.LinkColumn("Link", display_text="Open", width="small"),
            },
        )

with tab_news:
    cat_choices = ["all"] + [c["id"] for c in categories if "id" in c]
    table_cat = st.pills(
        "Category",
        options=cat_choices,
        format_func=lambda cid: "All" if cid == "all" else cat_labels.get(cid, cid),
        default="all",
        selection_mode="single",
        label_visibility="collapsed",
        key="news_table_cat",
    )
    if not table_cat:
        table_cat = "all"

    visible_news = (
        filtered_news
        if table_cat == "all"
        else [item for item in filtered_news if item.get("category") == table_cat]
    )

    if not visible_news:
        st.info("No news items match your current filters.")
    else:
        df_news = items_to_df(visible_news, tz, alert_keywords, True, cat_labels)[
            ["Badge", "Category", "Tag", "Alert", "Date (IST)", "Title", "Link", "Summary"]
        ]
        st.dataframe(
            df_news,
            width="stretch",
            hide_index=True,
            column_config={
                "Badge": st.column_config.TextColumn("Source", width="small"),
                "Category": st.column_config.TextColumn("Category", width="small"),
                "Tag": st.column_config.TextColumn("Fresh", width="small"),
                "Alert": st.column_config.TextColumn("Alert", width="small"),
                "Date (IST)": st.column_config.TextColumn("Date (IST)", width="small"),
                "Title": st.column_config.TextColumn("Headline", width="large"),
                "Link": st.column_config.LinkColumn("Link", display_text="Open", width="small"),
                "Summary": st.column_config.TextColumn("Summary", width="medium"),
            },
        )

with tab_analytics:
    left, right = st.columns(2)
    with left:
        st.subheader("Items by Source")
        if all_filtered:
            src_counts = (
                pd.Series([i.get("badge") or i.get("source_id") for i in all_filtered])
                .value_counts()
                .rename("Items")
                .to_frame()
            )
            st.bar_chart(src_counts)
        else:
            st.caption("No items to chart.")

    with right:
        st.subheader("News by Category")
        if filtered_news:
            cat_counts = (
                pd.Series(
                    [cat_labels.get(i.get("category", ""), i.get("category", "")) for i in filtered_news]
                )
                .value_counts()
                .rename("Items")
                .to_frame()
            )
            st.bar_chart(cat_counts)
        else:
            st.caption("No news items to chart.")

with tab_health:
    st.subheader("Current Source Status")
    if sources_map:
        status_rows = [
            {
                "Source": s.get("name", sid),
                "Badge": s.get("badge", ""),
                "Group": s.get("group", ""),
                "Status": s.get("status", ""),
                "Items": s.get("item_count", 0),
                "Last Success (IST)": format_ist(s.get("last_success_at"), tz),
                "Error": s.get("error") or "",
                "URL": s.get("url", ""),
            }
            for sid, s in sources_map.items()
        ]
        st.dataframe(
            pd.DataFrame(status_rows),
            width="stretch",
            hide_index=True,
            column_config={
                "URL": st.column_config.LinkColumn("URL", display_text="Open", width="small"),
            },
        )
    else:
        st.info("No status data available yet.")

    st.divider()
    st.subheader("Single-Source Scraper Tester")
    st.caption("Pick any source from config/sources.json to test fetching it live without running all sources.")

    all_config_sources = cfg.get("institutions", []) + cfg.get("news", [])
    if all_config_sources:
        by_id = {s["id"]: s for s in all_config_sources}
        test_id = st.selectbox(
            "Source to test",
            options=list(by_id.keys()),
            format_func=lambda k: f"{by_id[k]['name']} ({by_id[k].get('type', 'html')})",
        )
        if st.button("Run single test"):
            target = by_id[test_id]
            start = time.perf_counter()
            try:
                max_n = (
                    cfg.get("settings", {}).get("max_items_per_notice_source", 15)
                    if target in cfg.get("institutions", [])
                    else cfg.get("settings", {}).get("max_items_per_news_source", 18)
                )
                timeout = cfg.get("settings", {}).get("request_timeout_sec", 18)
                parsed = fetch_source(target, max_items=max_n, timeout=timeout, tz_name=tz_name)
                elapsed = round(time.perf_counter() - start, 2)
                st.session_state["single_test_result"] = {
                    "name": target["name"],
                    "ok": True,
                    "elapsed": elapsed,
                    "items": parsed,
                    "error": None,
                }
            except Exception as exc:
                elapsed = round(time.perf_counter() - start, 2)
                st.session_state["single_test_result"] = {
                    "name": target["name"],
                    "ok": False,
                    "elapsed": elapsed,
                    "items": [],
                    "error": str(exc),
                }

        res = st.session_state.get("single_test_result")
        if res:
            if res["ok"]:
                st.success(f"{res['name']}: fetched {len(res['items'])} items in {res['elapsed']}s")
                if res["items"]:
                    st.dataframe(
                        pd.DataFrame(
                            [
                                {
                                    "Published": i.get("published_at") or "None",
                                    "Title": i.get("title") or "",
                                    "Link": i.get("url") or "",
                                }
                                for i in res["items"]
                            ]
                        ),
                        width="stretch",
                        hide_index=True,
                        column_config={
                            "Link": st.column_config.LinkColumn("Link", display_text="Open", width="small"),
                        },
                    )
                    with st.expander("Inspect raw JSON output"):
                        st.json(res["items"])
            else:
                st.error(f"{res['name']} failed in {res['elapsed']}s: {res['error']}")
