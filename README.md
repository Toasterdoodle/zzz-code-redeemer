# ZZZ code redeemer on macOS

Use Python 3.11 or newer. From this directory, create the environment if needed.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Sign in interactively once, then test the saved session in separate processes.

```sh
.venv/bin/python -m zzz_redeemer login
.venv/bin/python -m zzz_redeemer status
.venv/bin/python -m zzz_redeemer run --dry-run
```

Login saves the validated session and cookies in the current user's macOS Keychain.
The bot never saves the password. Authenticated commands try the saved cookies
first. If HoYoverse rejects them, the bot requests new cookies once and saves
them only after verifying a linked ZZZ character. If HoYoverse rejects the
refresh credential too, run login again. Logout removes the local Keychain entry.

## Redeem live codes

Check the character shown by `status` before submitting. Redemption is irreversible.

```sh
.venv/bin/python -m zzz_redeemer run --redeem
```

With multiple linked ZZZ characters, add `--uid 123456789` using the intended
character's UID. Without a selection the bot stops before submitting anything.
The public `--server` override only works with `--dry-run`.

Each run checks [ZenlessCodes](https://zenlesscodes.com/) for active codes,
filters known server restrictions and submits eligible codes six seconds apart.
The bot stores no claim history. HoYoverse determines whether a code was
already used. Check in-game mail for rewards.

A cooldown triggers one delayed retry. If redemption rejects the cookies,
the bot refreshes once and verifies the same character before retrying.
Unresolved failures stop the batch with a nonzero exit code. After a timeout
the last submission may have succeeded. The next run can try all codes again.

## Six-hour dry run

Run under the same macOS user with access to the login Keychain. The Mac
must be awake when cron triggers. This example is for the current checkout.
It previews codes without redeeming them. It is not installed automatically.

```cron
0 */6 * * * cd "$HOME/Documents/projects/zzz-code-redeemer" && .venv/bin/python -m zzz_redeemer run --dry-run
```

A successful authenticated preview exits with status 0. If authentication
fails, any public preview is unfiltered and the command exits nonzero.
For a public, server-specific preview that never needs Keychain or a login,
append `--server America`, `--server Europe`, `--server Asia` or `--server "TW, HK, MO"`.
Public previews cannot confirm previous claims or account eligibility.

To schedule live submissions, replace `--dry-run` with `--redeem` in the cron
example and include `--uid` to pin the job to a specific character.

## Modal deployment

The scheduled app
uses the main environment and runs at 00:00, 06:00, 12:00 and 18:00 UTC.
The local CLI still uses Keychain. For cloud management use the same Modal
profile and environment that own the deployment (tested with Modal 1.7.1).

To verify the deployed version without claiming codes, run

```sh
.venv/bin/python -c 'import modal; print(modal.Function.from_name("zzz-code-redeemer", "check", environment_name="main").remote())'
```

After a new local login, refresh the cloud session with
`.venv/bin/python modal_example.py upload`. This resets the schedule to preview.
The app stores the session in the zzz-code-redeemer Secret, separate from email.
To deploy a code change, run `.venv/bin/modal deploy modal_example.py --env main`.

### Successful redemption emails

In Modal's main environment, the zzz-email Secret currently uses ZZZ_EMAIL_PROVIDER
for the Resend key. RESEND_API_KEY is also supported and takes precedence.
Use a Resend Sending access key. The default resend.dev
sender can only send to the Resend account's own email, which must match the
recipient. Set ZZZ_EMAIL_TO in the zzz-email Secret or put the recipient address
alone in a local `.email-recipient` file before deploying. The local address
takes precedence when deploying and is excluded from Git. Keep the key out of source control.
The scheduled function and the optional one-off test in modal_verify.py use
this Secret. The deployed check function does not. Live scheduled runs require
a configured key. The local CLI can use the same environment variable optionally.

Switch subsequent scheduled runs to live mode with
`.venv/bin/python modal_example.py redeem`. Return to previews with
`.venv/bin/python modal_example.py preview`. Neither command triggers a run.

Each new claim triggers one email. The bot retries transient delivery errors
with the same idempotency key. A permanent email failure marks the run as failed
after processing the batch. It does not undo a claim or queue mail for later runs.
Check Modal logs for failures. Preview runs never send notifications.

## Continuous deployment

[GitHub Actions](.github/workflows/deploy.yml) runs the unit tests on
Python 3.12 for pushes to `main`. A successful test job allows the deploy job
to publish `modal_example.py` to Modal's `main` environment with the commit
SHA as its tag. Failed tests leave the running version in place. Deploying
preserves the current mode and schedule and does not trigger redemption.

The deploy step uses repository secrets `MODAL_TOKEN_ID` and
`MODAL_TOKEN_SECRET` for the `zzz-github-deploy` service user. When rotating
that identity, replace both values in GitHub Actions secrets. Keep the game
session in Modal's `zzz-code-redeemer` Secret and the Resend key and
`ZZZ_EMAIL_TO` in `zzz-email`. GitHub runners have no local recipient file.
