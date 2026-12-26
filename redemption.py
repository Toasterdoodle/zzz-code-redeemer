"""Stateless, sequential redemption for a single verified ZZZ character."""

import asyncio
from collections import Counter

import aiohttp
import genshin
from genshin import errors

import preview
import zzz_email

INTERVAL = 6
BACKOFF = 15


class RedemptionError(Exception):
    pass


class NotificationError(RedemptionError):
    pass


def target(roles, uid):
    if uid is None and len(roles) != 1:
        raise RedemptionError("Multiple ZZZ characters. Use status and select one with --uid.")
    for role in roles:
        if (uid is None or role.uid == uid) and role.uid and role.server:
            return role
    raise RedemptionError("No matching linked ZZZ character. Check status and --uid.")


async def submit(client, role, code):
    for attempt in range(2):
        try:
            async with asyncio.timeout(30):
                await client.redeem_code(code, uid=role.uid, game=genshin.Game.ZZZ,
                                         region=role.server)
            return "redeemed"
        except (errors.RedemptionClaimed, errors.AlreadyClaimed):
            return "already claimed"
        except errors.RedemptionRegionLock:
            return "region locked"
        except errors.RedemptionInvalid as exc:
            return {-2001: "expired", -2006: "usage limit reached",
                    -2014: "not active"}.get(exc.retcode, "invalid")
        except errors.RedeemGameLevelTooLow:
            raise RedemptionError("Character level too low for redemption.") from None
        except (errors.RedemptionCooldown, errors.TooManyRequests, aiohttp.ClientResponseError) as exc:
            if isinstance(exc, aiohttp.ClientResponseError) and exc.status != 429:
                raise
            if attempt:
                raise RedemptionError("Still rate limited. Stopping until the next run.") from None
            delay = BACKOFF
            if isinstance(exc, aiohttp.ClientResponseError) and exc.headers:
                wait = exc.headers.get("Retry-After")
                if wait:
                    if not wait.isdecimal() or int(wait) > 120:
                        raise RedemptionError("Rate limited. Retry on the next run.") from None
                    delay = max(delay, int(wait))
            print(f"Rate limited. Retrying {code} in {delay}s.", flush=True)
            await asyncio.sleep(delay)


async def redeem(client, roles, uid, refresh):
    role = target(roles, uid)
    codes = await preview.fetch_codes()
    candidates = [code for code, (_, regions) in codes.items()
                  if preview.allowed_on(role.server_name, regions)]
    print(f"Redeeming for {role.nickname!r} ({role.server_name!r}) • https://zenlesscodes.com/ (CC BY 4.0)")
    counts = Counter()
    refreshed = False
    mail_failures = 0
    try:
        for index, code in enumerate(candidates):
            if index:
                await asyncio.sleep(INTERVAL)
            print(f"Submitting {code}", flush=True)
            try:
                outcome = await submit(client, role, code)
            except errors.InvalidCookies:
                # Character lookup and redemption can reject different cookies.
                if refreshed:
                    raise
                refreshed = True
                client, updated = await refresh()
                if target(updated, role.uid).server != role.server:
                    raise RedemptionError("Character server changed. Stopping.")
                outcome = await submit(client, role, code)
            counts[outcome] += 1
            print(f"  {outcome}", flush=True)
            if outcome == "redeemed" and zzz_email.api_key():
                try:
                    accepted = await zzz_email.notify(code)
                except Exception:
                    # A delivery failure must never retry a claim or stop the batch.
                    accepted = False
                if accepted:
                    print(f"Email accepted for {code}.")
                else:
                    mail_failures += 1
                    print(f"Email failed for {code}. Redemption succeeded.")
    except errors.InvalidCookies:
        raise RedemptionError("Redemption session rejected after refresh. Run login again.") from None
    except errors.GenshinException as exc:
        raise RedemptionError(f"HoYoverse stopped redemption ({type(exc).__name__}, {exc.retcode}).") from None
    except (TimeoutError, aiohttp.ClientError) as exc:
        raise RedemptionError(f"Redemption interrupted ({type(exc).__name__}). "
                              "The last result is unknown. Check in-game mail.") from None
    finally:
        pending = len(candidates) - sum(counts.values())
        skipped = len(codes) - pending - counts["redeemed"] - counts["already claimed"]
        print(f"Summary: {counts['redeemed']} redeemed, {counts['already claimed']} already claimed, "
              f"{skipped} skipped, {pending} unresolved.")
    if mail_failures:
        raise NotificationError(f"{mail_failures} redemption emails failed. Check Resend settings.")
