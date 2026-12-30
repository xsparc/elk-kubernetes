#!/usr/bin/env python3
"""Exercise actual ingestion, rejection, idempotency and a Kibana data view."""

import argparse
import contextlib
import json
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import uuid


def request(port, path, body=None, *, method=None):
    data = (
        body
        if isinstance(body, bytes)
        else json.dumps(body).encode()
        if body is not None
        else None
    )
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json", "kbn-xsrf": "elk-lab-smoke"},
    )
    with urllib.request.urlopen(req, timeout=10) as response:
        payload = response.read(1024 * 1024 + 1)
        if len(payload) > 1024 * 1024:
            raise RuntimeError("HTTP response exceeded test bound")
        return response.status, payload


def decoded(port, path, body=None, *, method=None):
    return json.loads(request(port, path, body, method=method)[1])


def eventually(action, description, timeout=120):
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            value = action()
            if value:
                return value
        except (OSError, ValueError) as error:
            last_error = type(error).__name__
        time.sleep(1)
    raise RuntimeError(f"Timed out: {description}; last error class: {last_error}")


@contextlib.contextmanager
def forwards(context):
    if not re.fullmatch(r"kind-elk-lab(?:-[a-z0-9-]+)?", context):
        raise ValueError("Use an explicitly selected disposable kind-elk-lab context.")
    processes = []
    with tempfile.TemporaryFile() as log:
        try:
            for service, local, remote in (
                ("elasticsearch", 19200, 9200),
                ("logstash", 18080, 8080),
                ("kibana", 15601, 5601),
            ):
                subprocess.run(
                    [
                        "kubectl",
                        "--context",
                        context,
                        "-n",
                        "elk-lab",
                        "rollout",
                        "status",
                        "deployment/" + service,
                        "--timeout=600s",
                    ],
                    check=True,
                    timeout=620,
                )
                process = subprocess.Popen(
                    [
                        "kubectl",
                        "--context",
                        context,
                        "-n",
                        "elk-lab",
                        "port-forward",
                        "--address=127.0.0.1",
                        "service/" + service,
                        f"{local}:{remote}",
                    ],
                    stdout=log,
                    stderr=log,
                )
                processes.append(process)
            eventually(
                lambda: (
                    decoded(19200, "/_cluster/health")["status"] in ("yellow", "green")
                ),
                "Elasticsearch",
            )
            eventually(
                lambda: (
                    decoded(15601, "/api/status")["status"]["overall"]["level"]
                    == "available"
                ),
                "Kibana",
                180,
            )
            if any(process.poll() is not None for process in processes):
                raise RuntimeError(
                    "A local port-forward failed; reserve ports 18080, 19200 and 15601."
                )
            yield
        finally:
            for process in processes:
                process.terminate()
            for process in processes:
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def rejection_field(source):
    """Require an exact fixed vocabulary without logging rejected payloads."""
    if set(source) - {"@timestamp", "@version", "error"}:
        raise ValueError("unexpected rejection fields")
    error = source.get("error")
    if not isinstance(error, dict) or set(error) != {"code", "field"}:
        raise ValueError("unexpected rejection shape")
    field = error["field"]
    if field not in ("json", "object", "event_id", "service", "message", "level"):
        raise ValueError("unexpected rejection category")
    if error["code"] != ("invalid_json" if field == "json" else "invalid_event"):
        raise ValueError("inconsistent rejection code")
    return field


def run():
    event_id = "smoke-" + uuid.uuid4().hex
    event = {
        "event_id": event_id,
        "service": "checkout",
        "level": "info",
        "message": "Order accepted â€” cafÃ©",
    }
    for _ in range(2):
        status, _ = request(18080, "/", event)
        assert status == 202, status
    query = {"query": {"term": {"event_id": event_id}}}

    def find_event():
        result = decoded(19200, "/elk-lab-events/_search", query)
        return result["hits"]["hits"] if result["hits"]["total"]["value"] == 1 else None

    hits = eventually(find_event, "one indexed document after duplicate delivery")
    document = hits[0]["_source"]
    assert hits[0]["_id"] == event_id
    assert document["message"] == event["message"] and document["service"] == {
        "name": "checkout"
    }
    assert (
        document["level"] == "info"
        and "payload" not in document
        and "http" not in document
    )

    from confirm import matches, matches_batch

    assert matches(event)
    replacement = {**event, "message": "Révision ✓", "private": "drop-me"}
    assert request(18080, "/", replacement)[0] == 202
    eventually(lambda: matches(replacement), "updated event under the same ID")
    assert not matches(event)

    # Count only this run's increase; repeated smoke runs are supported without deleting indexes.
    try:
        before = decoded(19200, "/elk-lab-rejected/_count")["count"]
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        before = 0
    invalid_inputs = [
        b"{broken-json",
        {"message": "private-do-not-retain"},
        {**event, "event_id": event_id + "-bad", "level": "fatal"},
        {**event, "event_id": "../invalid", "message": "private-do-not-retain"},
        {**event, "service": {"name": "private-do-not-retain"}},
        {**event, "message": "x" * 2049},
    ]
    for invalid in invalid_inputs:
        assert request(18080, "/", invalid)[0] == 202
    eventually(
        lambda: (
            decoded(19200, "/elk-lab-rejected/_count")["count"]
            == before + len(invalid_inputs)
        ),
        "rejection records",
    )
    rejected = decoded(
        19200,
        "/elk-lab-rejected/_search",
        {"size": 100, "sort": [{"@timestamp": "desc"}]},
    )["hits"]["hits"]
    fields = {rejection_field(row["_source"]) for row in rejected}
    assert {"json", "event_id", "service", "message", "level"} <= fields
    import rejections

    report = decoded(19200, "/elk-lab-rejected/_search", rejections.query(15))
    counts = dict(rejections.breakdown(report))
    assert counts["event_id"] >= 2
    assert all(counts[field] >= 1 for field in ("json", "service", "level", "message"))
    assert (
        decoded(
            19200,
            "/elk-lab-events/_count",
            {"query": {"term": {"event_id": event_id + "-bad"}}},
        )["count"]
        == 0
    )
    # The sender retains the original event. Correct and retry the same ID.
    corrected = {**event, "event_id": event_id + "-bad", "level": "warn"}
    for _ in range(2):
        assert request(18080, "/", corrected)[0] == 202

    def recovered():
        hits = decoded(
            19200,
            "/elk-lab-events/_search",
            {"query": {"term": {"event_id": corrected["event_id"]}}},
        )["hits"]
        return (
            hits["total"]["value"] == 1
            and hits["hits"][0]["_source"]["level"] == "warn"
            and hits["hits"][0]["_id"] == corrected["event_id"]
        )

    eventually(recovered, "one corrected document after retry")
    assert matches_batch([replacement, corrected])
    assert not matches_batch([corrected, event])
    try:
        request(18080, "/", b"x" * 65537)
    except urllib.error.HTTPError as error:
        assert error.code == 413, error.code
    else:
        raise AssertionError("Oversized HTTP input accepted")

    from service_errors import report

    service = "smoke-" + uuid.uuid4().hex
    for index, level in enumerate(("info", "error", "error")):
        sample = {
            **event,
            "event_id": f"{service}-{index}",
            "service": service,
            "level": level,
        }
        assert request(18080, "/", sample)[0] == 202
    expected = {"service": service, "events": 3, "errors": 2, "error_percent": 66.67}
    eventually(lambda: expected in report(15)["services"], "service error aggregation")

    view = decoded(
        15601,
        "/api/data_views/data_view",
        {
            "data_view": {
                "id": "elk-lab-events",
                "title": "elk-lab-events",
                "name": "ELK lab events",
                "timeFieldName": "@timestamp",
            },
            "override": True,
        },
    )["data_view"]
    assert view["title"] == "elk-lab-events"
    saved = decoded(15601, "/api/data_views/data_view/elk-lab-events")["data_view"]
    assert saved["timeFieldName"] == "@timestamp"
    print(
        "PASS: real JSON ingestion, UTF-8 fields, duplicate identity, redacted rejection categories, corrected retry, 64 KiB bound, Kibana data view"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True)
    options = parser.parse_args()
    with forwards(options.context):
        run()
