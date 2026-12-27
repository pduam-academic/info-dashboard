from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from parsers import fetch_source

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "sources.json"
DATA_DIR = ROOT / "data"


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def sort_key(item: dict[str, Any]) -> str:
    return (
        item.get("effective_date")
        or item.get("published_at")
        or item.get("first_seen_at")
        or ""
    )


def is_within_retention(item: dict[str, Any], cutoff: datetime, tz: ZoneInfo) -> bool:
    raw = item.get("published_at") or item.get("first_seen_at")
    if not raw:
        return True
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=tz)
        return dt >= cutoff
    except Exception:
        return True


def process_group(
    sources: list[dict[str, Any]],
    prev_items: list[dict[str, Any]],
    prev_statuses: dict[str, dict[str, Any]],
    max_items: int,
    timeout: int,
    retention_days: int,
    tz_name: str,
    now_iso: str,
    enforce_retention: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    tz = ZoneInfo(tz_name)
    cutoff = datetime.now(tz) - timedelta(days=retention_days)

    prev_by_id = {item["id"]: item for item in prev_items if "id" in item}
    prev_by_source: dict[str, list[dict[str, Any]]] = {}
    for item in prev_items:
        prev_by_source.setdefault(item.get("source_id", ""), []).append(item)

    merged_by_id: dict[str, dict[str, Any]] = {}
    statuses: dict[str, dict[str, Any]] = {}

    for src in sources:
        sid = src["id"]
        if not src.get("enabled", True):
            statuses[sid] = {
                "id": sid,
                "name": src["name"],
                "badge": src["short_badge"],
                "group": src.get("category", "institutional"),
                "url": src["url"],
                "status": "paused",
                "item_count": 0,
                "last_success_at": prev_statuses.get(sid, {}).get("last_success_at"),
                "error": None,
            }
            print(f"[PAUSED]   {sid}")
            continue

        try:
            fetched = fetch_source(
                src, max_items=max_items, timeout=timeout, tz_name=tz_name
            )
            if not fetched and prev_by_source.get(sid):
                raise RuntimeError("Zero items parsed; retaining last known snapshot")

            kept_count = 0
            for item in fetched:
                old = prev_by_id.get(item["id"])
                item["first_seen_at"] = (
                    old["first_seen_at"]
                    if old and old.get("first_seen_at")
                    else now_iso
                )
                item["effective_date"] = item["published_at"] or item["first_seen_at"]

                if (not enforce_retention) or is_within_retention(item, cutoff, tz):
                    if item["id"] not in merged_by_id:
                        kept_count += 1
                    merged_by_id[item["id"]] = item

            status_label = "ok" if kept_count > 0 else "empty"
            statuses[sid] = {
                "id": sid,
                "name": src["name"],
                "badge": src["short_badge"],
                "group": src.get("category", "institutional"),
                "url": src["url"],
                "status": status_label,
                "item_count": kept_count,
                "last_success_at": now_iso,
                "error": None,
            }
            print(f"[{status_label.upper():<8}] {sid}: {kept_count} items")

        except Exception as exc:
            # Graceful fallback: preserve cached items from the previous run
            fallback_items = [
                item
                for item in prev_by_source.get(sid, [])
                if (not enforce_retention) or is_within_retention(item, cutoff, tz)
            ]
            for item in fallback_items:
                merged_by_id[item["id"]] = item

            err_msg = str(exc)[:180]
            statuses[sid] = {
                "id": sid,
                "name": src["name"],
                "badge": src["short_badge"],
                "group": src.get("category", "institutional"),
                "url": src["url"],
                "status": "degraded",
                "item_count": len(fallback_items),
                "last_success_at": prev_statuses.get(sid, {}).get("last_success_at"),
                "error": err_msg,
            }
            print(f"[DEGRADED] {sid}: {err_msg} (kept {len(fallback_items)} cached)")

    final_items = sorted(merged_by_id.values(), key=sort_key, reverse=True)
    return final_items, statuses


def main() -> None:
    cfg = load_json(CONFIG_PATH, {})
    settings = cfg.get("settings", {})
    tz_name = settings.get("timezone", "Asia/Kolkata")
    tz = ZoneInfo(tz_name)
    now_iso = datetime.now(tz).isoformat(timespec="seconds")

    prev_notices = load_json(DATA_DIR / "notices.json", {}).get("items", [])
    prev_news = load_json(DATA_DIR / "news.json", {}).get("items", [])
    prev_status_map = load_json(DATA_DIR / "status.json", {}).get("sources", {})

    print(f"Starting fetch at {now_iso} ({tz_name})")

    notices, notice_statuses = process_group(
        sources=cfg.get("institutions", []),
        prev_items=prev_notices,
        prev_statuses=prev_status_map,
        max_items=settings.get("max_items_per_notice_source", 15),
        timeout=settings.get("request_timeout_sec", 18),
        retention_days=settings.get("retention_days", 30),
        tz_name=tz_name,
        now_iso=now_iso,
        enforce_retention=False,
    )

    news, news_statuses = process_group(
        sources=cfg.get("news", []),
        prev_items=prev_news,
        prev_statuses=prev_status_map,
        max_items=settings.get("max_items_per_news_source", 18),
        timeout=settings.get("request_timeout_sec", 18),
        retention_days=settings.get("retention_days", 30),
        tz_name=tz_name,
        now_iso=now_iso,
        enforce_retention=True,
    )

    all_statuses = {**notice_statuses, **news_statuses}
    degraded_count = sum(1 for s in all_statuses.values() if s["status"] == "degraded")

    save_json(
        DATA_DIR / "notices.json",
        {"updated_at": now_iso, "count": len(notices), "items": notices},
    )
    save_json(
        DATA_DIR / "news.json",
        {
            "updated_at": now_iso,
            "categories": cfg.get("categories", []),
            "count": len(news),
            "items": news,
        },
    )
    save_json(
        DATA_DIR / "status.json",
        {
            "updated_at": now_iso,
            "timezone": tz_name,
            "degraded_count": degraded_count,
            "sources": all_statuses,
        },
    )
    print(
        f"Done: {len(notices)} notices, {len(news)} news items, {degraded_count} degraded."
    )


if __name__ == "__main__":
    main()
