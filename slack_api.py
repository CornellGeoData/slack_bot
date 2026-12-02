"""Shared Slack Web API helper for every script in this repo (one app, one bot token).

All Slack calls go through `slack()`, which retries on HTTP 429 (rate limiting).
"""
import os
import time

import requests


def _headers():
    return {"Authorization": f"Bearer {os.environ['SLACK_BOT_TOKEN']}"}


def slack(method, *, post=False, **params):
    """Call a Slack Web API method and return the JSON response.
    GET with query params by default; post=True sends a form-encoded POST
    (needed for methods with large or JSON-valued params, e.g. files.completeUploadExternal).
    Raises RuntimeError if Slack answers ok=false."""
    while True:
        url = f"https://slack.com/api/{method}"
        if post:
            r = requests.post(url, headers=_headers(), data=params, timeout=30)
        else:
            r = requests.get(url, headers=_headers(), params=params, timeout=30)
        if r.status_code == 429:  # rate limited
            wait = int(r.headers.get("Retry-After", 5))
            print(f"  rate limited on {method}, retrying in {wait} s")
            time.sleep(wait)
            continue
        j = r.json()
        if not j.get("ok"):
            raise RuntimeError(f"{method}: {j.get('error')}")
        return j


def load_env(path):
    """Minimal .env loader (KEY=VALUE lines, # comments) so local scripts need no extra
    dependency. Values already set in the environment win."""
    try:
        lines = open(path).read().splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip().removeprefix("export ").strip(), value.strip().strip("'\""))
