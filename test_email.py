import os
import unittest
from unittest.mock import MagicMock, patch

import zzz_email


class EmailTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"RESEND_API_KEY": "fake", "ZZZ_EMAIL_TO": "recipient@example.com"}))
        http = self.enterContext(patch("zzz_email.aiohttp.ClientSession"))
        self.post = MagicMock()
        http.return_value.__aenter__.return_value.post = self.post
        self.enterContext(patch("zzz_email.asyncio.sleep"))

    def response(self, status):
        result = MagicMock()
        result.__aenter__.return_value.status = status
        return result

    async def test_provider_field(self):
        with patch.dict(os.environ, {"ZZZ_EMAIL_PROVIDER": "resend", "ZZZ_EMAIL_TO": "recipient@example.com"}, clear=True):
            self.assertFalse(await zzz_email.notify("TEST"))
            self.post.assert_not_called()
            os.environ["ZZZ_EMAIL_PROVIDER"] = "re_example"
            self.post.return_value = self.response(200)
            self.assertTrue(await zzz_email.notify("TEST"))
            self.assertEqual(self.post.call_args.kwargs["headers"]["Authorization"], "Bearer re_example")

    async def test_retry_same_message(self):
        self.post.side_effect = [self.response(503), self.response(200)]
        self.assertTrue(await zzz_email.notify("TESTCODE"))
        first, retry = self.post.call_args_list
        self.assertEqual(first, retry)
        self.assertTrue(first.kwargs["headers"]["Idempotency-Key"])
        self.assertEqual(first.kwargs["json"]["to"], ["recipient@example.com"])
        self.assertIn("TESTCODE", first.kwargs["json"]["subject"])

    async def test_no_retry_on_unauthorized(self):
        self.post.return_value = self.response(401)
        self.assertFalse(await zzz_email.notify("TESTCODE"))
        self.post.assert_called_once()
