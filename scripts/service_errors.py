"""Rank service errors in an isolated lab over a recent ingestion window."""

import argparse
import json
import sys
from collections.abc import Callable
from typing import Any

from smoke import decoded


def report(minutes: int, fetch: Callable[..., Any] = decoded) -> dict[str, Any]:
    if type(minutes) is not int or not 1 <= minutes <= 1440:
        raise ValueError("window must be 1 to 1440 minutes")
    query = {
        "size": 0,
        "query": {"range": {"@timestamp": {"gte": f"now-{minutes}m", "lte": "now"}}},
        "aggs": {
            "services": {
                "terms": {
                    "field": "service.name",
                    "size": 100,
                    "order": {"_key": "asc"},
                },
                "aggs": {"errors": {"filter": {"term": {"level": "error"}}}},
            }
        },
    }
    data = fetch(
        19200, "/elk-lab-events/_search?allow_partial_search_results=false", query
    )
    if data["timed_out"] or data["_shards"]["failed"]:
        raise ValueError("incomplete search")
    services = data["aggregations"]["services"]
    if services["sum_other_doc_count"] or len(services["buckets"]) > 100:
        raise ValueError("service limit exceeded")
    rows: list[dict[str, Any]] = []
    for bucket in services["buckets"]:
        total, errors = bucket["doc_count"], bucket["errors"]["doc_count"]
        name = bucket["key"]
        if (
            type(total) is not int
            or type(errors) is not int
            or total <= 0
            or not 0 <= errors <= total
            or not isinstance(name, str)
            or not 1 <= len(name) <= 64
        ):
            raise ValueError("invalid service bucket")
        rows.append(
            {
                "service": name,
                "events": total,
                "errors": errors,
                "error_percent": round(errors * 100 / total, 2),
            }
        )
    rows.sort(key=lambda row: (-row["errors"], row["service"]))
    return {"window_minutes": minutes, "services": rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, default=15)
    args = parser.parse_args()
    try:
        result = report(args.minutes)
    except (ValueError, KeyError, OSError, TypeError, RuntimeError, OverflowError):
        print(
            "Cannot produce a complete service report. Check the window, index and port forward.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
