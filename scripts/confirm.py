"""Check that a synthetic event matches the current local indexed document."""

import argparse
import http.client
import json
import re
from pathlib import Path


def matches(event: dict) -> bool:
    key = event["event_id"]
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key):
        raise ValueError
    expected = {
        "event_id": key,
        "service": {"name": event["service"]},
        "message": event["message"],
        "level": event["level"],
    }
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
        source = row["_source"]
        if not isinstance(source, dict):
            raise TypeError
        return (
            row["_id"] == key
            and row["_index"] == "elk-lab-events"
            and row["found"] is True
            and isinstance(source.get("@timestamp"), str)
            and {k: v for k, v in source.items() if k not in ("@timestamp", "@version")}
            == expected
        )
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event", type=Path)
    args = parser.parse_args()
    try:
        with args.event.open("rb") as stream:
            data = stream.read(65537)
        if len(data) > 65536:
            raise ValueError
        if matches(json.loads(data.decode("utf-8"))):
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
