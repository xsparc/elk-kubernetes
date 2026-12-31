"""Check that a synthetic event matches the current local indexed document."""

import argparse
import http.client
import json
import re
from pathlib import Path


def expected_source(event: dict) -> dict:
    key = event["event_id"]
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key):
        raise ValueError
    return {
        "event_id": key,
        "service": {"name": event["service"]},
        "message": event["message"],
        "level": event["level"],
    }


def same_document(row: dict, expected: dict) -> bool:
    source = row["_source"]
    if not isinstance(source, dict):
        raise TypeError
    return (
        row["_id"] == expected["event_id"]
        and row["_index"] == "elk-lab-events"
        and row["found"] is True
        and isinstance(source.get("@timestamp"), str)
        and {k: v for k, v in source.items() if k not in ("@timestamp", "@version")}
        == expected
    )


def matches_batch(events: list[dict]) -> bool:
    """Reconcile one bounded batch without sending its messages to the server."""
    if not isinstance(events, list) or not 1 <= len(events) <= 16:
        raise ValueError
    expected = [expected_source(event) for event in events]
    ids = [item["event_id"] for item in expected]
    if len(set(ids)) != len(ids):
        raise ValueError
    conn = http.client.HTTPConnection("127.0.0.1", 19200, timeout=5)
    try:
        conn.request(
            "POST",
            "/elk-lab-events/_mget",
            json.dumps({"ids": ids}),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        raw = response.read(1048577)
        if response.status != 200 or len(raw) > 1048576:
            raise ValueError
        rows = json.loads(raw)["docs"]
        if not isinstance(rows, list) or len(rows) != len(ids):
            raise ValueError
        matched = True
        for row, item in zip(rows, expected, strict=True):
            if (
                not isinstance(row, dict)
                or "error" in row
                or row["_id"] != item["event_id"]
                or row["_index"] != "elk-lab-events"
                or type(row["found"]) is not bool
            ):
                raise ValueError
            if not row["found"] or not same_document(row, item):
                matched = False
        return matched
    finally:
        conn.close()


def matches(event: dict) -> bool:
    expected = expected_source(event)
    key = expected["event_id"]
    conn = http.client.HTTPConnection("127.0.0.1", 19200, timeout=5)
    try:
        conn.request("GET", f"/elk-lab-events/_doc/{key}")
        response = conn.getresponse()
        if response.status == 404:
            return False
        raw = response.read(65537)
        if response.status != 200 or len(raw) > 65536:
            raise ValueError
        row = json.loads(raw)
        return same_document(row, expected)
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event", type=Path)
    parser.add_argument(
        "--batch", action="store_true", help="compare a JSON array of 1–16 unique IDs"
    )
    args = parser.parse_args()
    try:
        with args.event.open("rb") as stream:
            data = stream.read(65537)
        if len(data) > 65536:
            raise ValueError
        value = json.loads(data.decode("utf-8"))
        check = matches_batch if args.batch else matches
        if check(value):
            print("Indexed event matches.")
            return 0
        print("Event missing or different.")
        return 1
    except (
        OSError,
        http.client.HTTPException,
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
    ):
        print("Cannot confirm event. Check the input and local port forward.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
