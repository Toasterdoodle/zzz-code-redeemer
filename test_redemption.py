import io
import os
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import AsyncMock, Mock, patch

import zzz_redeemer as cli
import redemption
from genshin import Client, errors
from genshin.models.hoyolab.record import GenshinAccount


class RedemptionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"RESEND_API_KEY": "fake"}))
        self.notify = self.enterContext(patch("zzz_email.notify", return_value=True))
        self.output = io.StringIO()
        self.enterContext(redirect_stdout(self.output))
        self.store = Mock()
        session = cli.SavedSession(stoken="secret", ltuid_v2="1", ltmid_v2="mid",
                                   account_id_v2="1", account_mid_v2="mid",
                                   ltoken_v2="lt", cookie_token_v2="cookie")
        self.store.get_password.return_value = session.model_dump_json()
        def save(service, key, value):
            self.store.get_password.return_value = value
        self.store.set_password.side_effect = save
        self.role = GenshinAccount(game_biz="nap_global", game_uid=123, nickname="Proxy",
                                   level=50, region="prod_gf_us", region_name="America")
        self.roles = self.enterContext(patch.object(Client, "get_game_accounts", new_callable=AsyncMock))
        self.roles.return_value = [self.role]
        self.feed = self.enterContext(patch("preview.fetch_codes", return_value={
            "CODE": ("reward", []), "OTHER": ("reward", ["Asia"])}))
        self.sleep = self.enterContext(patch("redemption.asyncio.sleep"))
        self.refresh = self.enterContext(patch.object(cli, "fetch_cookie_with_stoken_v2",
            return_value={"ltoken_v2": "new", "cookie_token_v2": "new-cookie"}))
        # Exercise the installed library's real redeem_code up to its HTTP boundary.
        self.request = self.enterContext(patch.object(Client, "request", new_callable=AsyncMock))

    async def test_live_payload_and_repeat_without_history(self):
        for _ in range(2):
            await cli.run("redeem", self.store)
        self.assertEqual(self.request.await_count, 2)
        self.assertEqual(self.notify.await_count, 2)
        kwargs = self.request.await_args.kwargs
        self.assertEqual(kwargs["method"], "POST")
        for field, value in dict(uid=123, region="prod_gf_us", cdkey="CODE", game_biz="nap_global").items():
            self.assertEqual(kwargs["data"][field], value)
        self.store.set_password.assert_not_called()
        self.assertIn("1 redeemed, 0 already claimed, 1 skipped", self.output.getvalue())

    async def test_mixed_results(self):
        self.feed.return_value = {f"TEST{i}": ("", []) for i in range(5)}
        self.request.side_effect = [errors.RedemptionClaimed(), errors.RedemptionInvalid({"retcode": -2001}),
                                    errors.RedemptionInvalid(), errors.RedemptionRegionLock(), None]
        await cli.run("redeem", self.store)
        self.assertEqual(self.sleep.await_count, 4)
        self.notify.assert_awaited_once_with("TEST4")
        for text in ["expired", "invalid", "region locked", "1 redeemed, 1 already claimed, 3 skipped"]:
            self.assertIn(text, self.output.getvalue())

    async def test_multiple_roles(self):
        self.roles.return_value.append(self.role.model_copy(update={"uid": 456}))
        for uid in (None, 999):
            with self.assertRaises(cli.RedemptionError):
                await cli.run("redeem", self.store, uid=uid)
        self.request.assert_not_awaited()
        await cli.run("redeem", self.store, uid=456)
        self.assertEqual(self.request.await_args.kwargs["data"]["uid"], 456)

    async def test_cooldown(self):
        self.request.side_effect = [errors.RedemptionCooldown(), None]
        await cli.run("redeem", self.store)
        self.sleep.assert_awaited_once_with(redemption.BACKOFF)
        self.assertEqual(self.request.await_count, 2)

    async def test_persistent_rate_limit(self):
        self.request.side_effect = errors.TooManyRequests()
        with self.assertRaisesRegex(cli.RedemptionError, "rate limited"):
            await cli.run("redeem", self.store)
        self.assertEqual(self.request.await_count, 2)
        self.assertIn("1 unresolved", self.output.getvalue())

    async def test_refresh_rechecks_character(self):
        self.request.side_effect = errors.InvalidCookies()
        self.roles.side_effect = [[self.role], [self.role.model_copy(update={"uid": 456})]]
        with self.assertRaisesRegex(cli.RedemptionError, "No matching"):
            await cli.run("redeem", self.store)
        self.request.assert_awaited_once()

    async def test_refresh_once(self):
        self.request.side_effect = [errors.InvalidCookies(), None]
        await cli.run("redeem", self.store)
        self.refresh.assert_awaited_once()
        self.assertEqual(self.request.await_count, 2)

    async def test_unknown_outcome(self):
        self.request.side_effect = TimeoutError()
        with self.assertRaisesRegex(cli.RedemptionError, "unknown"):
            await cli.run("redeem", self.store)
        self.request.assert_awaited_once()

    async def test_no_public_fallback(self):
        self.store.get_password.return_value = None
        with self.assertRaises(cli.UserError):
            await cli.run("redeem", self.store)
        self.feed.assert_not_awaited()
        self.request.assert_not_awaited()

    async def test_dry_run_never_submits(self):
        await cli.run("run", self.store)
        self.request.assert_not_awaited()
        self.notify.assert_not_awaited()

    async def test_email_failure_does_not_repeat_or_stop_redemptions(self):
        self.feed.return_value = {"FIRST": ("", []), "SECOND": ("", [])}
        self.notify.side_effect = [False, True]
        with self.assertRaisesRegex(cli.RedemptionError, "1 redemption emails failed"):
            await cli.run("redeem", self.store)
        self.assertEqual(self.request.await_count, 2)
        self.assertEqual(self.notify.await_count, 2)
        self.assertIn("2 redeemed", self.output.getvalue())

    async def test_no_email_key_locally(self):
        del os.environ["RESEND_API_KEY"]
        await cli.run("redeem", self.store)
        self.notify.assert_not_awaited()

    def test_cli_rejects_ambiguous_modes(self):
        for flags in [[], ["--dry-run", "--redeem"], ["--redeem", "--server", "America"]]:
            with patch("sys.argv", ["cli", "run", *flags]), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    cli.main()
                self.assertEqual(exc.exception.code, 2)
