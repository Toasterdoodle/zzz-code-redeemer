"""Preview or redeem ZZZ codes for a global HoYoverse account on macOS."""

import argparse
import asyncio
import getpass
import logging
import os
import ssl
import sys
import warnings

# aiohttp builds its default TLS context during import. Some python.org
# macOS installations have no CA bundle until Install Certificates is run.
import certifi

if not any(ssl.get_default_verify_paths()[:2]) and "SSL_CERT_DIR" not in os.environ:
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())

import aiohttp
import genshin
from genshin.client.manager.cookie import fetch_cookie_with_stoken_v2
from genshin.models.auth.cookie import AppLoginResult
from keyring.backends.macOS import Keyring
from keyring.errors import KeyringError
from preview import FeedError, preview
from redemption import RedemptionError, redeem

KEY = ("zzz-code-redeemer", "global-session")


class UserError(Exception):
    pass


async def login():
    if not sys.stdin.isatty():
        raise UserError("Run login interactively in Terminal.")
    account = input("HoYoverse email or username: ").strip()
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("HoYoverse password (hidden): ")
    if not account or not password:
        raise UserError("Email or username and password are required.")
    print("Complete any CAPTCHA in your browser and any email prompt here.")
    client = genshin.Client(game=genshin.Game.ZZZ)
    return await client.login_with_app_password(account, password, port=18763)


class SavedSession(AppLoginResult):
    # Older entries contain only the app session.
    ltoken_v2: str | None = None
    cookie_token_v2: str | None = None


async def characters(session):
    cookies = session.model_dump(exclude={"stoken"}, exclude_none=True)
    client = genshin.Client(cookies, game=genshin.Game.ZZZ)
    roles = await client.get_game_accounts()
    matches = [role for role in roles if role.game == genshin.Game.ZZZ]
    if not matches:
        raise UserError("No linked global ZZZ character found. Check your HoYoverse account.")
    return client, matches


async def authenticate(store, *, interactive=False, force_refresh=False):
    if interactive:
        result = await login()
        session = SavedSession(**result.to_dict())
    else:
        saved = store.get_password(*KEY)
        if not saved:
            raise UserError("No saved session. Run login first.")
        session = SavedSession.model_validate_json(saved)

    async with asyncio.timeout(30):
        if not force_refresh and session.ltoken_v2 and session.cookie_token_v2:
            try:
                client, roles = await characters(session)
            except genshin.errors.InvalidCookies:
                pass  # Refresh once, only on an explicit authentication rejection.
            else:
                print("Reused saved cookies without refreshing.")
                return client, roles

        app = session.model_dump(include=set(AppLoginResult.model_fields))
        try:
            tokens = await fetch_cookie_with_stoken_v2(app, token_types=[2, 4])
        except genshin.errors.InvalidCookies as exc:
            raise UserError(f"HoYoverse rejected session refresh ({exc.retcode}). "
                            "Run login locally to replace the session.") from None
        if not tokens.get("ltoken_v2") or not tokens.get("cookie_token_v2"):
            raise UserError("Incomplete HoYoverse refresh. Saved session unchanged.")
        session.ltoken_v2 = tokens["ltoken_v2"]
        session.cookie_token_v2 = tokens["cookie_token_v2"]
        try:
            client, roles = await characters(session)
        except genshin.errors.InvalidCookies as exc:
            raise UserError(f"HoYoverse rejected refreshed cookies during character lookup "
                            f"({exc.retcode}). Saved session unchanged.") from None

    encoded = session.model_dump_json()
    store.set_password(*KEY, encoded)
    if store.get_password(*KEY) != encoded:
        raise UserError("Keychain read-back failed. Could not verify the saved session.")
    if not interactive:
        print("Refreshed cookies and verified them in Keychain.")
    return client, roles


async def run(command, store, server=None, uid=None):
    if command == "logout":
        if store.get_password(*KEY):
            store.delete_password(*KEY)
        print("Local session cleared. This does not revoke remote sessions.")
        return
    if command == "run" and server:
        return await preview(server=server)

    try:
        client, roles = await authenticate(store, interactive=command == "login")
    except (UserError, KeyringError) as exc:
        if command != "run":
            raise
        reason = str(exc) if isinstance(exc, UserError) else "Keychain unavailable."
        print(reason, file=sys.stderr)
        await preview([])
        raise UserError("Public preview only. Account verification failed. "
                        "Use --server for a preview without authentication.") from None
    if command == "redeem":
        return await redeem(client, roles, uid, lambda: authenticate(store, force_refresh=True))
    if command == "run":
        return await preview(roles)
    if command == "login":
        print("Session and both cookies saved and verified in macOS Keychain.")
    print("Authenticated. Linked ZZZ characters:")
    for role in roles:
        print(f"  {role.nickname!r} | {role.server_name!r} | UID {role.uid} | Level {role.level}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("login", "status", "logout"):
        commands.add_parser(name)
    run_parser = commands.add_parser("run", help="Preview or redeem active codes")
    mode = run_parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--redeem", action="store_true", help="Submit codes for real")
    mode.add_argument(
        "--dry-run", action="store_true", help="List codes without submitting them"
    )
    run_parser.add_argument("--server", choices=["America", "Europe", "Asia", "TW, HK, MO"],
                            help="Preview a server without accessing your account")
    run_parser.add_argument("--uid", type=int, help="Linked ZZZ character UID for --redeem")
    args = parser.parse_args()
    if args.command == "run":
        if args.redeem and args.server:
            parser.error("--server is only for public dry runs")
        if args.dry_run and args.uid is not None:
            parser.error("--uid requires --redeem")
        if args.redeem:
            args.command = "redeem"
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(run(args.command, Keyring(), getattr(args, "server", None), getattr(args, "uid", None)))
        return 0
    except (UserError, FeedError, RedemptionError) as exc:
        message = str(exc)
    except (KeyboardInterrupt, EOFError):
        message = "Cancelled."
    except (genshin.errors.AccountLoginFail, genshin.errors.AccountDoesNotExist):
        message = "Login rejected. Check your HoYoverse email or username and password."
    except genshin.errors.InvalidCookies:
        message = "Session rejected. Run login again."
    except (genshin.errors.TooManyRequests, genshin.errors.VerificationCodeRateLimited,
            genshin.errors.OTPRateLimited):
        message = "HoYoverse rate limit reached. Wait before retrying."
    except KeyringError:
        message = "Keychain unavailable. Unlock your login keychain and allow access."
    except (aiohttp.ClientConnectorCertificateError, ssl.SSLCertVerificationError):
        message = "TLS certificate verification failed. Check your CA bundle and system clock."
    except aiohttp.ClientConnectorDNSError:
        message = "DNS lookup failed. Check your network or DNS settings."
    except TimeoutError:
        message = "HoYoverse request timed out. Retry later."
    except aiohttp.ClientError as exc:
        message = f"HoYoverse connection failed ({type(exc).__name__})."
    except Exception as exc:
        # Library exceptions may contain credentials or full API responses.
        message = f"Command failed ({type(exc).__name__})."
    print(message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
