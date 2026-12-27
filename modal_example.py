"""Optional Modal entry point. Importing this file does not upload or deploy anything."""

import asyncio
import logging
import os
import sys

import modal
from zzz_email import email_secrets

NAME = "zzz-code-redeemer"
SESSION = "ZZZ_SESSION"
secret = modal.Secret.from_name(NAME, required_keys=[SESSION])
app = modal.App(NAME)
image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install_from_requirements("requirements.txt")
    .add_local_python_source("zzz_redeemer", "preview", "redemption", "zzz_email", "monitoring")
)


class ModalStore:
    """Adapter for the CLI's synchronous session store. Only used inside Modal."""

    def get_password(self, service, account):
        return os.environ.get(SESSION)

    def set_password(self, service, account, value):
        # Update the named Secret for future containers before the local copy.
        secret.update({SESSION: value})
        os.environ[SESSION] = value


def execute(live):
    import zzz_redeemer as bot
    from monitoring import JobFailure
    from redemption import NotificationError

    logging.disable(logging.CRITICAL)
    try:
        return asyncio.run(bot.run("redeem" if live else "run", ModalStore()))
    except bot.UserError as exc:
        raise JobFailure(str(exc), "Authentication or account verification failed") from None
    except bot.FeedError as exc:
        raise JobFailure(str(exc), "Code discovery failed") from None
    except NotificationError as exc:
        raise JobFailure(str(exc), "Redemption email failed") from None
    except bot.RedemptionError as exc:
        raise JobFailure(str(exc), "Redemption failed") from None
    except Exception as exc:
        # Never forward raw API responses or validation errors to the dashboard.
        raise RuntimeError(f"ZZZ job failed ({type(exc).__name__}). Check local status.") from None


@app.function(image=image, secrets=[secret], timeout=300, retries=0, single_use_containers=True)
def check():
    return execute(False)


scheduled_secrets = [secret, *email_secrets(), modal.Secret.from_name("zzz-monitoring")]


@app.function(image=image, secrets=scheduled_secrets, schedule=modal.Cron("0 */12 * * *"),
              timeout=300, retries=0, max_containers=1, single_use_containers=True)
def scheduled():
    from monitoring import JobFailure, monitor
    from zzz_email import api_key, recipient

    if os.environ.get("ZZZ_MODE") != "redeem":
        result = execute(False)
        result["email_configured"] = bool(api_key() and recipient())
        return result

    with monitor():
        if not api_key() or not recipient():
            raise JobFailure("Check the zzz-email Secret.", "Email configuration missing")
        return execute(True)


def configure(action):
    # Only run on the Mac. No credentials in CLI arguments or temporary files.
    if action == "upload":
        import zzz_redeemer as bot

        saved = bot.Keyring().get_password(*bot.KEY)
        if not saved:
            raise SystemExit("Run local login first.")
        session = bot.SavedSession.model_validate_json(saved)
        if not session.ltoken_v2 or not session.cookie_token_v2:
            raise SystemExit("Run local login to populate both cookies.")
        values = {SESSION: saved, "ZZZ_MODE": "preview"}
        modal.Secret.objects.create(NAME, values, allow_existing=True)
        # create with allow_existing does not replace an existing secret.
        secret.update(values)
        print("Uploaded session. Scheduled mode is preview.")
    else:
        secret.update({"ZZZ_MODE": action})
        print(f"Scheduled mode set to {action}.")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in {"upload", "preview", "redeem"}:
        raise SystemExit("Usage: python modal_example.py upload|preview|redeem")
    try:
        configure(sys.argv[1])
    except Exception as exc:
        raise SystemExit(f"Configuration failed ({type(exc).__name__}). Check Modal profile and login.") from None
