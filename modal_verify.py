"""One-off deployment checks, never scheduled."""
import modal
from zzz_email import email_secrets

app = modal.App("zzz-verify")
image = modal.Image.debian_slim(python_version="3.12").pip_install_from_requirements(
    "requirements.txt"
).add_local_python_source("zzz_email")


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
