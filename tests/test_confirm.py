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
