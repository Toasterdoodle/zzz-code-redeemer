# Zenless Zone Zero code redeemer

Preview active codes from [ZenlessCodes](https://zenlesscodes.com/) or redeem
them for a character on a global HoYoverse account. Run the CLI on macOS or
schedule it on Modal. Resend can email you when a claim succeeds.

## Try it without signing in

Use Python 3.11 or newer. From the repository root, install the dependencies
and preview codes for your server.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m zzz_redeemer run --dry-run --server America
```

Choose `America`, `Europe`, `Asia` or `"TW, HK, MO"`. This command skips Keychain
and filters the public feed by server. A preview cannot tell whether you've
already claimed a code or meet its requirements.

## Redeem on macOS

Sign in from an interactive terminal. Follow any CAPTCHA or email verification
prompts, then check the linked characters and preview their codes.

```sh
.venv/bin/python -m zzz_redeemer login
.venv/bin/python -m zzz_redeemer status
.venv/bin/python -m zzz_redeemer run --dry-run
```

**Redemption is irreversible.** With one linked character, run the following
command to submit all eligible codes. With multiple characters, append
`--uid YOUR_UID` using the numeric UID from `status`. Without a selection,
the bot stops before submitting anything.

```sh
.venv/bin/python -m zzz_redeemer run --redeem
```

The bot skips expired and region-incompatible codes, waits six seconds between
codes and retries a cooldown once. It keeps no claim history. HoYoverse reports
previous claims. If a request times out, the last claim may still have succeeded.
Check in-game mail for rewards.

### Session and privacy

- Login saves a validated session and cookies in macOS Keychain. The bot does
  not save your password. If cookie refresh fails, run `login` again.
- `.venv/bin/python -m zzz_redeemer logout` clears the local entry. Any session
  uploaded to Modal remains separate and the schedule continues.
- Login and status display character names and UIDs. Authenticated previews
  and redemption logs include character names. Redact these before sharing logs.
- Keep session data, API keys and recipient addresses out of Git and issues.
  The local files `.email-recipient`, `.env*` and `.modal.toml` are ignored.

## Optional scheduling

### Local cron

Replace the example directory with your checkout's absolute path. Run cron as
the same macOS user with access to Keychain. The Mac must be awake.

```cron
0 */6 * * * cd "/path/to/zzz-code-redeemer" && .venv/bin/python -m zzz_redeemer run --dry-run
```

If authentication fails, the command exits nonzero even if it shows an
unfiltered public preview. For live submissions, replace `--dry-run` with
`--redeem --uid YOUR_UID` and substitute your numeric UID.

### Modal

The scheduled function runs every six hours at 00:00, 06:00, 12:00 and 18:00 UTC.
**Scheduled redemption requires exactly one linked ZZZ character** because
the function does not pass a UID. Use the local CLI to select among characters.

After local login, install the optional Modal SDK. Run `modal setup` if you
haven't configured a profile. Use the same workspace and environment throughout.

```sh
.venv/bin/python -m pip install modal==1.7.1
.venv/bin/modal setup
export MODAL_ENVIRONMENT=main
```

Create a Modal Secret named `zzz-email` in `main` before deployment. The scheduled
function references it even in preview mode. For live runs, set both fields
in that Secret.

| Field | Value |
| --- | --- |
| `RESEND_API_KEY` | A Resend sending key. A key in `ZZZ_EMAIL_PROVIDER` also works as a fallback. |
| `ZZZ_EMAIL_TO` | Your Resend account email for the default `onboarding@resend.dev` sender. |

The next command uploads your Keychain session to the `zzz-code-redeemer`
Secret as `ZZZ_SESSION` and sets `ZZZ_MODE` to `preview`. Deploy the app, then
call its read-only `check` function to verify authentication and code discovery.

```sh
.venv/bin/python modal_example.py upload
.venv/bin/modal deploy modal_example.py --env main
.venv/bin/python -c 'import modal; print(modal.Function.from_name("zzz-code-redeemer", "check", environment_name="main").remote())'
```

After signing in again locally, repeat `upload` to replace the cloud session.
**Every upload resets the schedule to preview mode.** To enable live submissions
on the next scheduled run, use `.venv/bin/python modal_example.py redeem`.
Switch back with `.venv/bin/python modal_example.py preview`. Neither command
starts a run. In a new shell, set `MODAL_ENVIRONMENT=main` again first.

### Email notifications

Local redemption can also use `RESEND_API_KEY` and `ZZZ_EMAIL_TO` from the
environment. If the address is unset, the bot reads a single address from
`.email-recipient` in the repository root. When deploying from your Mac, a
local address from either source overrides the recipient in the Modal Secret.

Each new claim triggers one notification when email is configured. Transient
delivery errors are retried. A permanent failure marks the run as failed after
the batch finishes. It does not undo the claim or queue mail for a later run.
Previews never send email.

## Tests and continuous deployment

Run the unit tests locally with `.venv/bin/python -m unittest discover -v`.

On pushes to `main`, [GitHub Actions](.github/workflows/deploy.yml) runs the
tests on Python 3.12. If they pass, the workflow deploys to Modal's `main`
environment with the commit SHA as the tag. It preserves the scheduled mode.

For your own deployment, configure the Modal Secrets above and add
`MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` as GitHub Actions repository secrets.
The runner has no local recipient file. If you only run locally, disable the
deployment workflow in your copy to avoid failed deployments.

## Monitor live runs with Healthchecks.io

1. In [Healthchecks.io](https://healthchecks.io/checks/), create a check named
   **ZZZ Code Redeemer**. Choose Cron, schedule `0 */6 * * *`, UTC, and a
   ten-minute grace period. The bot's Modal timeout is five minutes.
2. Link the project's verified email integration to this check for both Down
   and Up events. Use the integration's test button to confirm delivery.
3. In the Modal main environment, create or edit the `zzz-monitoring` Secret
   before deploying. Set `HEALTHCHECKS_URL` to the base UUID ping URL
   (`https://hc-ping.com/<uuid>`). Keep it out of Git, logs and chat.
4. Verify connectivity with the following command. Look for a Log entry
   in the check's Events. It does not change status or run redemption.

```sh
.venv/bin/modal run --env main modal_verify.py::check_monitoring
```

The first completed live run should put a new check in the Up state. Confirm
the Start and Success entries after the next scheduled run. Each live run sends
a start ping and either success or failure. Errors send only a category.
Failures still appear in Modal logs. Already-claimed, expired and skipped
codes count as normal outcomes. Healthchecks can also detect missing runs
after the grace period, even when the function never starts.

Manual dry runs do not ping. If switching the schedule to preview intentionally,
pause the check too, then resume it when returning to live mode. Missing or
malformed monitoring configuration logs a warning and leaves redemption running.
Monitoring requests retry one transport or server failure. They never repeat
a redemption. Check the Events tab after changing the URL.
