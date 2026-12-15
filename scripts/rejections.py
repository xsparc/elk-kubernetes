"""Count recent ingestion rejections without retrieving event documents."""

import argparse
import http.client
import json

FIELDS = ("json", "object", "event_id", "service", "message", "level")


def query(minutes: int) -> dict:
    if not 1 <= minutes <= 1440:
        raise ValueError
    return {
        "size": 0,
        "track_total_hits": True,
        "query": {"range": {"@timestamp": {"gte": f"now-{minutes}m", "lte": "now"}}},
        "aggs": {"fields": {"terms": {"field": "error.field", "size": len(FIELDS)}}},
    }


def breakdown(response: dict) -> list[tuple[str, int]]:
    total = response["hits"]["total"]
    fields = response["aggregations"]["fields"]
    if (
        response["timed_out"] is not False
        or response["_shards"]["failed"] != 0
        or total["relation"] != "eq"
        or type(total["value"]) is not int
        or fields["sum_other_doc_count"] != 0
        or fields["doc_count_error_upper_bound"] != 0
    ):
        raise ValueError
    counts: dict[str, int] = {}
    for bucket in fields["buckets"]:
        name, count = bucket["key"], bucket["doc_count"]
        if name not in FIELDS or name in counts or type(count) is not int or count <= 0:
            raise ValueError
        counts[name] = count
    if sum(counts.values()) != total["value"]:
        raise ValueError
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, default=15)
    args = parser.parse_args()
    connection = http.client.HTTPConnection("127.0.0.1", 19200, timeout=10)
    try:
        connection.request(
            "POST",
            "/elk-lab-rejected/_search",
            json.dumps(query(args.minutes)),
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        raw = response.read(65537)
        if response.status != 200 or len(raw) > 65536:
            raise ValueError
        rows = breakdown(json.loads(raw))
    except (
        OSError,
        http.client.HTTPException,
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
    ):
        print("No complete rejection report. Check the window, index and port forward.")
        return 2
    finally:
        connection.close()
    print("field count")
    for field, count in rows:
        print(field, count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
