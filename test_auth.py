import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import AsyncMock, Mock, patch

import zzz_redeemer as cli
import genshin
from genshin.models.hoyolab.record import GenshinAccount


class AuthTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Mock()
        self.store.get_password.return_value = None
        def save(service, key, value):
            self.assertEqual((service, key), cli.KEY)
            self.store.get_password.return_value = value
        self.store.set_password.side_effect = save
        self.output = io.StringIO()
        self.enterContext(redirect_stdout(self.output))
        self.session = cli.AppLoginResult(stoken="secret", ltuid_v2="123", ltmid_v2="mid",
                                          account_id_v2="123", account_mid_v2="mid")
        self.enterContext(patch.object(cli, "login", return_value=self.session))
        self.exchange = self.enterContext(patch.object(cli, "fetch_cookie_with_stoken_v2",
            return_value={"ltoken_v2": "temporary", "cookie_token_v2": "temporary"}))
        self.accounts = self.enterContext(patch.object(genshin.Client, "get_game_accounts", new_callable=AsyncMock))
        self.accounts.return_value = [
            GenshinAccount(game_biz=game, game_uid=123, nickname=name, level=10,
                           region="prod_gf_us", region_name="America")
            for game, name in [("nap_global", "Proxy"), ("hk4e_global", "Traveler")]
        ]

    async def test_round_trip(self):
        await cli.run("login", self.store)
        saved = self.store.set_password.call_args.args[2]
        self.assertEqual(cli.SavedSession.model_validate_json(saved).ltoken_v2, "temporary")
        await cli.run("status", self.store)
        self.assertEqual(self.exchange.await_count, 1)
        self.assertEqual(self.accounts.await_count, 2)
        self.assertNotIn("temporary", self.output.getvalue())
        output = self.output.getvalue()
        self.assertIn("Reused saved cookies", output)
        self.assertEqual(output.count("Proxy"), 2)
        self.assertNotIn("Traveler", output)
        self.assertNotIn("secret", output)
        await cli.run("logout", self.store)
        self.store.delete_password.assert_called_once_with(*cli.KEY)

    async def test_stale_keychain_readback(self):
        self.store.set_password.side_effect = None
        self.store.get_password.return_value = self.session.model_dump_json()
        with self.assertRaisesRegex(cli.UserError, "Keychain read-back failed"):
            await cli.run("login", self.store)
        self.assertNotIn("saved and verified", self.output.getvalue())

    async def test_missing_session(self):
        with self.assertRaises(cli.UserError):
            await cli.run("status", self.store)
        self.exchange.assert_not_called()

    async def test_unlinked_account(self):
        self.accounts.return_value = self.accounts.return_value[1:]
        with self.assertRaises(cli.UserError):
            await cli.run("login", self.store)
        self.store.set_password.assert_not_called()

    async def test_incomplete_exchange(self):
        self.exchange.return_value = {}
        with self.assertRaises(cli.UserError):
            await cli.run("login", self.store)
        self.store.set_password.assert_not_called()

    async def test_dry_run(self):
        self.store.get_password.return_value = self.cached()
        with patch("preview.fetch_codes", return_value={"TEST": ("50 Denny", ["America"])}) as feed:
            await cli.run("run", self.store)
        feed.assert_awaited_once_with()
        self.assertIn("would try 1", self.output.getvalue())
        self.assertIn("TEST", self.output.getvalue())
        self.store.set_password.assert_not_called()

    async def test_public_server(self):
        with patch("preview.fetch_codes", return_value={"TEST": ("50 Denny", ["America"])}):
            await cli.run("run", self.store, "Asia")
        self.assertIn("would try 0", self.output.getvalue())
        self.assertIn("Skipped", self.output.getvalue())
        self.store.get_password.assert_not_called()

    async def test_public_fallback(self):
        with patch("preview.fetch_codes", return_value={}), redirect_stderr(io.StringIO()):
            with self.assertRaisesRegex(cli.UserError, "Public preview only"):
                await cli.run("run", self.store)
        self.assertIn("All servers", self.output.getvalue())

    def cached(self):
        return cli.SavedSession(**self.session.to_dict(), ltoken_v2="old-lt",
                                cookie_token_v2="old-cookie").model_dump_json()

    async def test_migrate_and_reuse_across_runs(self):
        self.store.get_password.return_value = self.session.model_dump_json()
        await cli.run("status", self.store)
        for _ in range(4):
            await cli.run("status", self.store)
        self.exchange.assert_awaited_once()
        self.store.set_password.assert_called_once()
        cli.login.assert_not_awaited()

    async def test_expired_then_renewed(self):
        self.store.get_password.return_value = self.cached()
        self.accounts.side_effect = [genshin.errors.InvalidCookies(), self.accounts.return_value]
        await cli.run("status", self.store)
        self.exchange.assert_awaited_once_with(self.session.to_dict(), token_types=[2, 4])
        self.assertEqual(self.accounts.await_count, 2)
        renewed = cli.SavedSession.model_validate_json(self.store.set_password.call_args.args[2])
        self.assertEqual(renewed.cookie_token_v2, "temporary")
        self.assertEqual(renewed.stoken, self.session.stoken)

    async def test_revoked_session(self):
        self.store.get_password.return_value = self.cached()
        self.accounts.side_effect = genshin.errors.InvalidCookies()
        self.exchange.side_effect = genshin.errors.InvalidCookies({"retcode": -100, "message": "secret"})
        with self.assertRaisesRegex(cli.UserError, "refresh .*100") as error:
            await cli.run("status", self.store)
        self.assertNotIn("secret", str(error.exception))
        self.store.set_password.assert_not_called()
        self.exchange.assert_awaited_once()
        cli.login.assert_not_awaited()

    async def test_failed_retry_preserves_session(self):
        self.store.get_password.return_value = self.cached()
        self.accounts.side_effect = genshin.errors.InvalidCookies()
        with self.assertRaisesRegex(cli.UserError, "character lookup"):
            await cli.run("status", self.store)
        self.assertEqual(self.accounts.await_count, 2)
        self.exchange.assert_awaited_once()
        self.store.set_password.assert_not_called()

    async def test_timeout_does_not_refresh(self):
        self.store.get_password.return_value = self.cached()
        self.accounts.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await cli.run("status", self.store)
        self.exchange.assert_not_called()
        self.store.set_password.assert_not_called()

    def test_filter_codes(self):
        from datetime import datetime, UTC
        from preview import parse_codes, FeedError
        now = datetime(2026, 12, 26, tzinfo=UTC)
        rows = [{"code": " test "}, {"code": "TEST"}, {"code": "OLD", "expires_date": "2026-12-25"},
                {"code": "END", "expires_at": "2026-12-26T08:00:00+08:00"}]
        data = {"codes": [dict(row, status="active") for row in rows] +
                [{"code": "EXPIRED", "status": "expired"}]}
        self.assertEqual(list(parse_codes(data, now)), ["TEST"])
        with self.assertRaises(FeedError):
            parse_codes({}, now)
