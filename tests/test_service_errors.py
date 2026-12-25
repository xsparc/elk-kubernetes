import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from service_errors import report


def response(*pairs, omitted=0):
    buckets = [
        {"key": name, "doc_count": total, "errors": {"doc_count": errors}}
        for name, total, errors in pairs
    ]
    return {
        "timed_out": False,
        "_shards": {"failed": 0},
        "aggregations": {
            "services": {"sum_other_doc_count": omitted, "buckets": buckets}
        },
    }


class ServiceReportTests(unittest.TestCase):
    def test_rank_round_and_scope(self):
        fetch = Mock(return_value=response(("web", 3, 2), ("api", 4, 2), ("db", 2, 0)))
        rows = report(60, fetch)["services"]
        self.assertEqual([r["service"] for r in rows], ["api", "web", "db"])
        self.assertEqual([r["error_percent"] for r in rows], [50, 66.67, 0])
        port, path, body = fetch.call_args.args
        self.assertEqual(port, 19200)
        self.assertTrue(path.startswith("/elk-lab-events/"))
        self.assertEqual(body["query"]["range"]["@timestamp"]["gte"], "now-60m")
        self.assertEqual(body["size"], 0)

    def test_empty(self):
        self.assertEqual(report(1440, Mock(return_value=response()))["services"], [])

    def test_no_partial_or_impossible_counts(self):
        for data in (
            response(omitted=1),
            response(("web", 1, 2)),
            response(("db", 0, 0)),
            {**response(), "timed_out": True},
            {**response(), "_shards": {"failed": 1}},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                report(1, Mock(return_value=data))

    def test_reject_bad_window_before_request(self):
        for minutes in (0, -1, 1441, True):
            fetch = Mock()
            with self.assertRaises(ValueError):
                report(minutes, fetch)
            fetch.assert_not_called()
