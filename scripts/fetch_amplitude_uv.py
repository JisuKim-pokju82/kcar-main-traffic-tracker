#!/usr/bin/env python3
"""
K Car Integrated Main (12/23) Traffic Tracker - Amplitude Daily UV Collector
Runs autonomously on GitHub Actions (ubuntu-latest) with incremental local JSON caching.
Reads AMPLITUDE_API_KEY and AMPLITUDE_SECRET_KEY from environment variables.
"""
import argparse
import base64
import concurrent.futures
import json
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
BASE_URL = "https://amplitude.com/api/2/events/segmentation"


def kst_now() -> datetime:
    return datetime.now(KST)


def call_amplitude(event_type: str, start: str, end: str, auth_header: str, group_by_platform: bool = False, max_retries: int = 5):
    if group_by_platform:
        e_obj = {"event_type": event_type, "group_by": [{"type": "user", "value": "platform"}]}
    else:
        e_obj = {"event_type": event_type}

    qs = urllib.parse.urlencode({
        "e": json.dumps(e_obj, ensure_ascii=False, separators=(",", ":")),
        "m": "uniques",
        "start": start,
        "end": end,
        "i": "1",
    })
    url = f"{BASE_URL}?{qs}"
    req = urllib.request.Request(url, headers={"Authorization": auth_header, "User-Agent": "KCar-eBiz-TrafficTracker/1.1"})

    for attempt in range(max_retries + 1):
        # Gentle pacing to avoid Amplitude 429 burst limits
        time.sleep(0.18 if attempt == 0 else 0)
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                return payload.get("data")
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                try:
                    wait_sec = float(retry_after) if retry_after else (1.8 * (2 ** attempt) + random.uniform(0.3, 1.2))
                except ValueError:
                    wait_sec = 1.8 * (2 ** attempt) + random.uniform(0.3, 1.2)
                wait_sec = min(wait_sec, 30.0)
                print(
                    f"[RETRY {attempt + 1}/{max_retries}] '{event_type}' (platform={group_by_platform}) "
                    f"HTTP {exc.code} -> sleeping {wait_sec:.1f}s",
                    file=sys.stderr,
                )
                time.sleep(wait_sec)
                continue
            print(f"[WARN] Failed query '{event_type}' (platform={group_by_platform}): {exc}", file=sys.stderr)
            return None
        except Exception as exc:
            if attempt < max_retries:
                wait_sec = min(1.5 * (2 ** attempt) + random.uniform(0.2, 0.8), 20.0)
                print(
                    f"[RETRY {attempt + 1}/{max_retries}] '{event_type}' (platform={group_by_platform}) "
                    f"{exc} -> sleeping {wait_sec:.1f}s",
                    file=sys.stderr,
                )
                time.sleep(wait_sec)
                continue
            print(f"[WARN] Failed query '{event_type}' (platform={group_by_platform}): {exc}", file=sys.stderr)
            return None
    return None


def merge_series(old_dates, old_vals, new_dates, new_vals, merged_dates):
    val_map = {}
    if old_dates and old_vals:
        for d, v in zip(old_dates, old_vals):
            val_map[d] = int(v or 0)
    if new_dates and new_vals:
        for d, v in zip(new_dates, new_vals):
            val_map[d] = int(v or 0)
    return [val_map.get(d, 0) for d in merged_dates]


def main():
    parser = argparse.ArgumentParser(description="Fetch Amplitude Daily UV for K Car Integrated Main Tracker")
    parser.add_argument("--start-date", default="20261209", help="Baseline start YYYYMMDD (default: 20261209)")
    parser.add_argument("--end-date", default=None, help="End YYYYMMDD (default: KST today)")
    parser.add_argument("--mode", choices=["Incremental", "TodayOnly", "Full"], default="Incremental")
    parser.add_argument("--config", default="targets_config.json")
    parser.add_argument("--output-json", default="data/amplitude_uv_data.json")
    parser.add_argument("--output-js", default="data/amplitude_uv_data.js")
    args = parser.parse_args()

    api_key = os.environ.get("AMPLITUDE_API_KEY", "").strip()
    secret_key = os.environ.get("AMPLITUDE_SECRET_KEY", "").strip()
    if not api_key or not secret_key:
        print("[ERROR] AMPLITUDE_API_KEY and AMPLITUDE_SECRET_KEY environment variables are required.", file=sys.stderr)
        sys.exit(1)

    auth_token = base64.b64encode(f"{api_key}:{secret_key}".encode("ascii")).decode("ascii")
    auth_header = f"Basic {auth_token}"

    now = kst_now()
    today_dash = now.strftime("%Y-%m-%d")
    yesterday_dash = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    end_date = args.end_date or now.strftime("%Y%m%d")
    start_date = args.start_date

    with open(args.config, "r", encoding="utf-8") as f:
        config = json.load(f)

    existing = None
    if args.mode != "Full" and os.path.exists(args.output_json):
        try:
            with open(args.output_json, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except Exception:
            existing = None

    query_start = start_date
    query_end = end_date

    if args.mode == "TodayOnly" and existing and existing.get("dates"):
        query_start = now.strftime("%Y%m%d")
        query_end = end_date
    elif args.mode == "Incremental" and existing and existing.get("dates"):
        cached_set = set(existing["dates"])
        start_dt = datetime.strptime(start_date, "%Y%m%d")
        end_dt = datetime.strptime(end_date, "%Y%m%d")
        first_missing = None
        cur = start_dt
        while cur <= end_dt:
            d_str = cur.strftime("%Y-%m-%d")
            # Always re-fetch yesterday (to lock finalized numbers) and today (live), plus any missing dates
            if d_str not in cached_set or d_str in (yesterday_dash, today_dash):
                first_missing = cur
                break
            cur += timedelta(days=1)
        if first_missing is None:
            first_missing = end_dt
        query_start = first_missing.strftime("%Y%m%d")
        query_end = end_date

    print(f"[INFO] Mode={args.mode} | Querying Amplitude: {query_start} ~ {query_end} (Baseline start: {start_date})")

    def fetch_target(t):
        total_data = call_amplitude(t["event_type"], query_start, query_end, auth_header, False)
        plat_data = call_amplitude(t["event_type"], query_start, query_end, auth_header, True)
        return t, total_data, plat_data

    def fetch_gate(g):
        g_data = call_amplitude(g["event_type"], query_start, query_end, auth_header, False)
        return g, g_data

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        target_results = list(ex.map(fetch_target, config["targets"]))
        gate_results = list(ex.map(fetch_gate, config.get("gate_clicks", [])))

    new_dates = []
    for _, total_data, _ in target_results:
        if total_data and total_data.get("xValues"):
            new_dates = list(total_data["xValues"])
            break

    old_dates = existing.get("dates", []) if existing else []
    start_dash = datetime.strptime(start_date, "%Y%m%d").strftime("%Y-%m-%d")
    merged_dates = sorted({d for d in (old_dates + new_dates) if d >= start_dash})

    existing_items = {it["id"]: it for it in (existing.get("items", []) if existing else [])}
    existing_gates = {g["id"]: g for g in (existing.get("gate_clicks", []) if existing else [])}

    items_out = []
    for t, total_data, plat_data in target_results:
        ex_it = existing_items.get(t["id"])
        new_total = total_data["series"][0] if (total_data and total_data.get("series")) else []
        old_total = ex_it.get("daily_total", []) if ex_it else []
        merged_total = merge_series(old_dates, old_total, new_dates, new_total, merged_dates)

        new_plat_map = {"Web": [], "Android": [], "iOS": []}
        if plat_data and plat_data.get("seriesLabels"):
            for idx, lbl in enumerate(plat_data["seriesLabels"]):
                p_name = str(lbl[1]) if isinstance(lbl, list) and len(lbl) > 1 else str(lbl)
                if p_name in new_plat_map:
                    new_plat_map[p_name] = plat_data["series"][idx]

        merged_platforms = {}
        for p_key in ("Web", "Android", "iOS"):
            old_p = (ex_it.get("daily_platforms") or {}).get(p_key, []) if ex_it else []
            merged_platforms[p_key] = merge_series(old_dates, old_p, new_dates, new_plat_map[p_key], merged_dates)

        items_out.append({
            "id": t["id"],
            "category": t["category"],
            "name": t["name"],
            "event_type": t["event_type"],
            "landing_url": t["landing_url"],
            "old_entry": t["old_entry"],
            "new_entry": t["new_entry"],
            "new_direct": bool(t["new_direct"]),
            "note": t["note"],
            "total_period_uv": int(sum(merged_total)),
            "daily_total": merged_total,
            "daily_platforms": merged_platforms,
        })

    gate_out = []
    for g, g_data in gate_results:
        ex_g = existing_gates.get(g["id"])
        new_g = g_data["series"][0] if (g_data and g_data.get("series")) else []
        old_g = ex_g.get("daily_total", []) if ex_g else []
        merged_g = merge_series(old_dates, old_g, new_dates, new_g, merged_dates)
        gate_out.append({
            "id": g["id"],
            "name": g["name"],
            "event_type": g["event_type"],
            "total_period_uv": int(sum(merged_g)),
            "daily_total": merged_g,
        })

    failed_queries = sum(1 for _, td, pd in target_results if td is None or pd is None) + sum(
        1 for _, gd in gate_results if gd is None
    )
    run_status = "OK" if failed_queries == 0 else f"PARTIAL ({failed_queries} failed)"

    # Append cloud run log (keep latest 30 entries)
    prev_logs = (existing.get("run_logs", []) if existing else []) or []
    source_env = "GitHub Actions Cloud" if os.environ.get("GITHUB_ACTIONS") == "true" else "Local PC"
    new_log = {
        "timestamp": now.strftime("%Y-%m-%d %H:%M:%S KST"),
        "source": source_env,
        "mode": args.mode,
        "queried_range": f"{query_start}~{query_end}",
        "total_dates": len(merged_dates),
        "status": run_status,
    }
    run_logs = ([new_log] + prev_logs)[:30]

    output_obj = {
        "meta": {
            "generated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
            "start_date": start_date,
            "end_date": end_date,
            "last_query_range": f"{query_start} ~ {query_end} ({args.mode})",
            "last_source": source_env,
            "baseline_start": "2026-12-09",
            "baseline_end": "2026-12-22",
            "launch_date": "2026-12-23",
            "timezone": "Asia/Seoul",
            "metric": "Daily Unique Users (UV)",
        },
        "dates": merged_dates,
        "items": items_out,
        "gate_clicks": gate_out,
        "run_logs": run_logs,
    }

    os.makedirs(os.path.dirname(args.output_json) or ".", exist_ok=True)
    json_str = json.dumps(output_obj, ensure_ascii=False, indent=2)
    with open(args.output_json, "w", encoding="utf-8") as f:
        f.write(json_str)
    with open(args.output_js, "w", encoding="utf-8") as f:
        f.write(f"window.AMPLITUDE_DASHBOARD_DATA = {json_str};")

    print(f"[OK] Saved {len(items_out)} items, {len(gate_out)} gate events, {len(merged_dates)} dates ({source_env})")


if __name__ == "__main__":
    main()
