import contextlib
import io
import json
import sys
import unittest
from unittest.mock import patch

from scripts import rejections


def result():
    return {
        "timed_out": False,
        "_shards": {"failed": 0},
        "hits": {"total": {"value": 4, "relation": "eq"}},
        "aggregations": {
            "fields": {
                "sum_other_doc_count": 0,
                "doc_count_error_upper_bound": 0,
                "buckets": [
                    {"key": "json", "doc_count": 1},
                    {"key": "service", "doc_count": 3},
                ],
            }
        },
    }


class Rejections(unittest.TestCase):
    def test_counts_without_fetching_documents(self):
        with (
            patch.object(sys, "argv", ["report", "--minutes", "60"]),
            patch.object(rejections.http.client, "HTTPConnection") as client,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            connection = client.return_value
            response = connection.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps(result()).encode()
            self.assertEqual(rejections.main(), 0)
            args = connection.request.call_args.args
            self.assertEqual(args[:2], ("POST", "/elk-lab-rejected/_search"))
            body = json.loads(args[2])
            self.assertEqual(body["size"], 0)
            self.assertEqual(body["query"]["range"]["@timestamp"]["gte"], "now-60m")
            self.assertEqual(output.getvalue(), "field count\nservice 3\njson 1\n")
            connection.close.assert_called_once()

    def test_empty_partial_and_unexpected_buckets(self):
        for minutes in [0, 1441]:
            with self.assertRaises(ValueError):
                rejections.query(minutes)
        data = result()
        fields = data["aggregations"]["fields"]
        for buckets in [
            [],
            [{"key": "private", "doc_count": 4}],
            [{"key": "json", "doc_count": 2}] * 2,
        ]:
            fields["buckets"] = buckets
            with self.assertRaises(ValueError):
                rejections.breakdown(data)
        fields["buckets"] = []
        data["hits"]["total"]["value"] = 0
        self.assertEqual(rejections.breakdown(data), [])
        fields["sum_other_doc_count"] = 1
        with self.assertRaises(ValueError):
            rejections.breakdown(data)
        with self.assertRaises(ValueError):
            rejections.breakdown(dict(result(), timed_out=True))
