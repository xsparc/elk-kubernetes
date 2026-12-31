import contextlib
import io
import json
import sys
import unittest
from unittest.mock import patch

from scripts import confirm


class Confirm(unittest.TestCase):
    def test_current_source_only(self):
        event = {
            "event_id": "example",
            "service": "cart",
            "message": "private",
            "level": "warn",
        }
        source = {**event, "service": {"name": "cart"}, "@timestamp": "now"}
        row = {
            "_index": "elk-lab-events",
            "_id": "example",
            "_source": source,
            "found": True,
        }
        with patch.object(confirm.http.client, "HTTPConnection") as client:
            conn = client.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(row).encode()
            self.assertTrue(confirm.matches(event))
            conn.request.assert_called_once_with("GET", "/elk-lab-events/_doc/example")
            self.assertFalse(confirm.matches({**event, "level": "error"}))
            source["extra"] = "unexpected"
            response.read.return_value = json.dumps(row).encode()
            self.assertFalse(confirm.matches(event))
            response.status = 404
            self.assertFalse(confirm.matches(event))
            response.status = 200
            response.read.return_value = b"x" * 65537
            with self.assertRaises(ValueError):
                confirm.matches(event)
            self.assertEqual(conn.close.call_count, 5)

    def test_bad_id_never_reaches_http_or_output(self):
        with (
            patch.object(sys, "argv", ["confirm", "sample"]),
            patch.object(
                confirm.Path,
                "open",
                return_value=io.BytesIO(b'{"event_id":"../private"}'),
            ),
            patch.object(confirm.http.client, "HTTPConnection") as client,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(confirm.main(), 2)
            self.assertNotIn("private", output.getvalue())
            client.assert_not_called()

    def test_batch_uses_only_ids_and_distinguishes_partial_failure(self):
        event = {
            "event_id": "a",
            "level": "info",
            "service": "cart",
            "message": "private",
        }
        events = [event, {**event, "event_id": "b"}]
        rows = [
            {
                "_id": e["event_id"],
                "_index": "elk-lab-events",
                "found": True,
                "_source": {**e, "service": {"name": "cart"}, "@timestamp": "now"},
            }
            for e in events
        ]
        with patch.object(confirm.http.client, "HTTPConnection") as client:
            conn = client.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({"docs": rows}).encode()
            self.assertTrue(confirm.matches_batch(events))
            self.assertEqual(
                json.loads(conn.request.call_args.args[2]), {"ids": ["a", "b"]}
            )
            self.assertFalse(
                confirm.matches_batch([event, {**events[1], "message": "old"}])
            )
            missing = {"_id": "a", "_index": "elk-lab-events", "found": False}
            response.read.return_value = json.dumps(
                {"docs": [missing, rows[1]]}
            ).encode()
            self.assertFalse(confirm.matches_batch(events))
            for bad in [rows[:1], rows[::-1], [missing, {"error": "hidden"}]]:
                response.read.return_value = json.dumps({"docs": bad}).encode()
                with self.assertRaises(ValueError):
                    confirm.matches_batch(events)
            response.read.return_value = b"x" * 1048577
            with self.assertRaises(ValueError):
                confirm.matches_batch(events)
            self.assertEqual(conn.close.call_count, 7)

    def test_batch_rejects_ambiguous_ids_before_contact(self):
        item = {
            "event_id": "a",
            "service": "cart",
            "message": "private",
            "level": "error",
        }
        with patch.object(confirm.http.client, "HTTPConnection") as client:
            for events in [
                [],
                [item] * 17,
                [item, item],
                [item, {**item, "event_id": "../bad"}],
            ]:
                with self.assertRaises(ValueError):
                    confirm.matches_batch(events)
            client.assert_not_called()
