"""Read-only ZZZ code discovery. This module receives no account credentials."""

import re
from datetime import UTC, date, datetime

import aiohttp

URL = "https://zenlesscodes.com/api/codes"


class FeedError(Exception):
    pass


def clean(value):
    return "".join(c for c in str(value) if c.isprintable())[:200]


def parse_codes(data, now):
    if not isinstance(data, dict) or not isinstance(data.get("codes"), list):
        raise FeedError("Unexpected ZenlessCodes response. Check the feed format.")
    codes = {}
    for row in data["codes"]:
        if not isinstance(row, dict) or not isinstance(row.get("code"), str):
            raise FeedError("Invalid code entry from ZenlessCodes.")
        if row.get("status") != "active":
            continue
        code = row["code"].strip().upper()
        if not re.fullmatch("[A-Z0-9_-]{1,64}", code):
            raise FeedError("Unexpected code format from ZenlessCodes.")
        expiry = row.get("expires_at") or row.get("expires_date")
        if row.get("expires_at"):
            end = datetime.fromisoformat(expiry)
            if end.tzinfo is None:
                end = end.replace(tzinfo=UTC)
            if end <= now:
                continue
        elif expiry and date.fromisoformat(expiry) < now.date():
            continue
        regions = row.get("regions") or []
        if not isinstance(regions, list) or not all(isinstance(r, str) for r in regions):
            raise FeedError("Unexpected region data from ZenlessCodes.")
        detail = clean(row.get("rewards") or "Rewards unknown")
        if expiry:
            detail += f" | expires {clean(expiry)}"
        if regions:
            detail += " | " + clean(", ".join(regions))
        if row.get("same_reward_as"):
            detail += " | shared reward with " + clean(", ".join(row["same_reward_as"]))
        codes.setdefault(code, (detail, regions))
    return codes


async def fetch_codes():
    headers = {"User-Agent": "ZZZ-Code-Redeemer/0.1", "Accept": "application/json"}
    try:
        async with aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as client:
            async with client.get(URL) as response:
                if response.status != 200:
                    raise FeedError(f"ZenlessCodes returned HTTP {response.status}. Try again later.")
                data = await response.json()
        return parse_codes(data, datetime.now(UTC))
    except (aiohttp.ClientError, TimeoutError, ValueError, TypeError) as exc:
        raise FeedError(f"Could not read ZenlessCodes ({type(exc).__name__}).") from None


def region_key(name):
    key = re.sub(r"[^a-z]", "", name.lower())
    return {"americas": "america"}.get(key, key)


def allowed_on(region, regions):
    return not region or not regions or region_key(region) in map(region_key, regions)


async def preview(roles=(), *, server=None):
    codes = await fetch_codes()
    print("Dry run • Codes from https://zenlesscodes.com/ (CC BY 4.0)")
    targets = [(f"{role.nickname!r} ({role.server_name!r})", role.server_name) for role in roles]
    counts = []
    for label, region in targets or [(server or "All servers", server)]:
        attempts, skipped = [], []
        for code, (detail, regions) in codes.items():
            allowed = allowed_on(region, regions)
            (attempts if allowed else skipped).append(f"  {code:<22} {detail}")
        action = "would try" if region else "listed as active across all regions:"
        print(f"\n{label} — {action} {len(attempts)} codes")
        counts.append(len(attempts))
        for line in attempts:
            print(line)
        if skipped:
            print("Skipped for this server:")
            for line in skipped:
                print(line)
    print("\nNo codes submitted. Prior claims and account eligibility are unknown.")
    return {"authenticated": bool(roles), "eligible": counts, "submitted": 0}
