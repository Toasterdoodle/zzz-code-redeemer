"""Best-effort Healthchecks.io signals for scheduled live runs only."""

from contextlib import contextmanager
from http.client import HTTPSConnection
import os
import re
import time
from uuid import uuid4

BASE = re.compile(r"https://hc-ping\.com/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})/?")


class JobFailure(RuntimeError):
    """Keep the operator's local error separate from the alert text."""

    def __init__(self, message, category):
        super().__init__(message)
        self.category = category


def ping(signal, message, run_id=None):
    # Never print the URL, exception text, or response body: the UUID is private.
    url = os.environ.get("HEALTHCHECKS_URL", "").strip()
    match = BASE.fullmatch(url)
    if not match:
        print("Healthchecks URL missing or invalid. Check zzz-monitoring.")
        return False
    path = "/" + match[1] + {"start": "/start", "success": "", "failure": "/fail", "log": "/log"}[signal]
    if run_id:
        path += f"?rid={run_id}"
    for attempt in range(2):
        try:
            connection = HTTPSConnection("hc-ping.com", timeout=3)
            try:
                connection.request("POST", path, body=message.encode(),
                                   headers={"Content-Type": "text/plain; charset=utf-8"})
                response = connection.getresponse()
                if response.status == 200 and response.read(64).strip() == b"OK":
                    return True
                if response.status < 500:
                    break
            finally:
                connection.close()
        except Exception:
            # A transport failure must not abort or repeat a redemption.
            pass
        if attempt == 0:
            time.sleep(1)
    print(f"Healthchecks {signal} signal failed. Check zzz-monitoring and connectivity.")
    return False


@contextmanager
def monitor():
    run_id = uuid4()
    ping("start", "ZZZ live run started.", run_id)
    try:
        yield
    except Exception as exc:
        reason = exc.category if isinstance(exc, JobFailure) else "Unexpected error"
        ping("failure", f"{reason}. Check the scheduled function logs in Modal.", run_id)
        raise
    else:
        ping("success", "ZZZ live run completed.", run_id)
