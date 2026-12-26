"""Per-claim email via Resend. No HoYoverse credentials enter this module."""
import asyncio
import os
from pathlib import Path
from uuid import uuid4

import aiohttp


def recipient():
    configured = os.environ.get("ZZZ_EMAIL_TO", "").strip()
    if configured:
        return configured
    path = Path(__file__).with_name(".email-recipient")
    return path.read_text().strip() if path.is_file() else ""



def email_secrets():
    import modal

    secrets = [modal.Secret.from_name("zzz-email")]
    if modal.is_local() and (address := recipient()):
        secrets.append(modal.Secret.from_dict({"ZZZ_EMAIL_TO": address}))
    return secrets


def api_key():
    # The original provider field may still contain the placeholder "resend".
    provider = os.environ.get("ZZZ_EMAIL_PROVIDER", "").strip()
    return os.environ.get("RESEND_API_KEY", "").strip() or (
        provider if provider.startswith("re_") else ""
    )


async def notify(code):
    return await send(f"ZZZ code redeemed: {code}",
                      f"HoYoverse confirmed redemption of {code} in Zenless Zone Zero.\n\n"
                      "Open your in-game mailbox to collect the rewards.")


async def send(subject, text):
    key = api_key()
    destination = recipient()
    if not key or not destination:
        return False
    # One key per successful claim, shared across delivery retries only.
    headers = {"Authorization": f"Bearer {key}", "Idempotency-Key": str(uuid4())}
    payload = {
        "from": "ZZZ Redeemer <onboarding@resend.dev>",
        "to": [destination],
        "subject": subject,
        "text": text,
    }
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as client:
        for attempt in range(3):
            try:
                async with client.post("https://api.resend.com/emails", json=payload,
                                       headers=headers, allow_redirects=False) as response:
                    if 200 <= response.status < 300:
                        return True
                    if response.status != 429 and response.status < 500:
                        print(f"Email rejected (HTTP {response.status}). Check Resend settings.")
                        return False
            except (aiohttp.ClientError, TimeoutError):
                pass
            if attempt < 2:
                await asyncio.sleep(2 ** attempt)
    return False
