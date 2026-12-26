"""One-off deployment checks, never scheduled."""
import modal
from zzz_email import email_secrets

app = modal.App("zzz-verify")
image = modal.Image.debian_slim(python_version="3.12").pip_install_from_requirements(
    "requirements.txt"
).add_local_python_source("zzz_email", "monitoring")


@app.function(image=image, secrets=[modal.Secret.from_name("zzz-monitoring")], retries=0, timeout=30)
def check_monitoring():
    """Post a log event without marking the live check up or down."""
    import os
    from monitoring import BASE, ping
    url = os.environ.get("HEALTHCHECKS_URL", "").strip()
    if url in ("", "pending"):
        status = "Waiting for HEALTHCHECKS_URL in zzz-monitoring."
    elif not BASE.fullmatch(url):
        status = "Expected a base hc-ping.com UUID URL."
    elif ping("log", "ZZZ monitoring connection test from Modal. No codes submitted."):
        status = "Healthchecks confirmed the log event."
    else:
        status = "Healthchecks did not acknowledge the log event."
    print(status)
    return status


@app.function(image=image, secrets=email_secrets(), retries=0, timeout=45)
async def test_email():
    import zzz_email
    if not zzz_email.api_key():
        return "Missing Resend key"
    accepted = await zzz_email.send(
        "ZZZ Redeemer notification test",
        "This is a test of your Zenless Zone Zero bot on Modal. No code was redeemed. "
        "Once live, the bot will email you when HoYoverse confirms a new redemption.",
    )
    return "Resend accepted test" if accepted else "Resend did not confirm acceptance"


@app.function(image=image, secrets=[modal.Secret.from_name("zzz-code-redeemer")], retries=0)
def mode():
    import os
    return "live" if os.getenv("ZZZ_MODE") == "redeem" else "preview"
