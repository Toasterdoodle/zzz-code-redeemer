import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from uuid import uuid4

import monitoring


class MonitoringTests(unittest.TestCase):
    def setUp(self):
        self.token = str(uuid4())
        self.url = "https://hc-ping.com/" + self.token
        self.enterContext(patch.dict(os.environ, {"HEALTHCHECKS_URL": self.url}))
        self.http = self.enterContext(patch("monitoring.HTTPSConnection"))
        self.sleep = self.enterContext(patch("monitoring.time.sleep"))
        self.conn = self.http.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = b"OK"
        self.output = self.enterContext(redirect_stdout(io.StringIO()))

    def test_completed_run(self):
        with monitoring.monitor():
            pass
        start, success = self.conn.request.call_args_list
        self.assertEqual(start.args[0], "POST")
        self.assertTrue(start.args[1].startswith(f"/{self.token}/start?rid="))
        self.assertEqual(success.args[1], start.args[1].replace("/start", ""))

    def test_failure_preserves_exception_and_redacts_details(self):
        error = monitoring.JobFailure("secret payload", "Code discovery failed")
        with self.assertRaises(monitoring.JobFailure) as caught:
            with monitoring.monitor():
                raise error
        self.assertIs(caught.exception, error)
        start, fail = self.conn.request.call_args_list
        self.assertEqual(fail.args[1], start.args[1].replace("/start", "/fail"))
        self.assertIn(b"Code discovery failed", fail.kwargs["body"])
        self.assertNotIn(b"secret payload", fail.kwargs["body"])

    def test_unexpected_exception(self):
        with self.assertRaises(ValueError):
            with monitoring.monitor():
                raise ValueError(self.url)
        body = self.conn.request.call_args.kwargs["body"]
        self.assertIn(b"Unexpected error", body)
        self.assertNotIn(self.token.encode(), body)

    def test_monitor_outage_does_not_repeat_work_or_mask_error(self):
        self.conn.request.side_effect = OSError(self.url)
        calls = []
        with self.assertRaisesRegex(RuntimeError, "original"):
            with monitoring.monitor():
                calls.append(1)
                raise RuntimeError("original")
        self.assertEqual(calls, [1])
        self.assertEqual(self.conn.request.call_count, 4)
        self.assertNotIn(self.token, self.output.getvalue())

    def test_missing_or_malformed_url_does_not_block_work(self):
        for bad in ["", "pending", self.url + "/fail", "https://example.org/" + self.token]:
            os.environ["HEALTHCHECKS_URL"] = bad
            with monitoring.monitor():
                pass
        self.http.assert_not_called()

    def test_connectivity_check_and_ignored_ping(self):
        self.assertTrue(monitoring.ping("log", "test"))
        self.assertEqual(self.conn.request.call_args.args[1], f"/{self.token}/log")
        self.response.read.return_value = b"OK (not found)"
        self.assertFalse(monitoring.ping("log", "test"))

    def test_retries_transient_failure(self):
        self.conn.request.side_effect = [TimeoutError(), None]
        self.assertTrue(monitoring.ping("log", "test"))
        self.sleep.assert_called_once()
