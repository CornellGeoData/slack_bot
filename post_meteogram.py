"""Post today's meteogram (from the 12Z HRRR run) to a Slack channel.

Runs on the lab machine from cron at 9:45 (the image only exists locally, so this can't
run on GitHub Actions). The meteogram job starts at 9:30 but waits for the 12Z run to be
published, which can take hours, so this script posts the image as soon as it appears,
waiting until --wait-until at the latest. Each image is posted once (see STATE_FILE).

Config (environment, or the .env file next to this script, which is gitignored):
  SLACK_BOT_TOKEN     the archiver's xoxb- token; needs the files:write scope
  METEOGRAM_CHANNEL   channel ID of #bot (the bot must be invited there)
  METEOGRAM_DIR       optional, default ~/Desktop/downscaling/maps/meteograms

Usage:
  python3 post_meteogram.py              # cron: wait for today's image, post it
  python3 post_meteogram.py --no-wait    # post now if today's image exists
  python3 post_meteogram.py --dry-run    # find the image, print what would be posted
  python3 post_meteogram.py --file X.png # post a specific image (ignores the posted-once check)
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from slack_api import load_env, slack

HERE = Path(__file__).resolve().parent
STATE_FILE = Path.home() / ".local/state/slackbot/meteogram_last_posted"
POLL_SECONDS = 5 * 60
NAME = re.compile(r"(?P<place>.+)_(?P<date>\d{4}-\d{2}-\d{2})-(?P<hour>\d{2})z\.png$")


def log(msg):
    print(f"{datetime.now():%F %T} {msg}", flush=True)


def todays_image(folder):
    """Today's 12Z meteogram, e.g. cornell_university_2026-12-01-12z.png (UTC date)."""
    init = f"{datetime.now(timezone.utc):%Y-%m-%d}-12z.png"
    matches = sorted(Path(folder).glob(f"*_{init}"))
    return matches[-1] if matches else None


def finished_writing(path, settle=10):
    """Guard against posting a PNG that is still being written: size must be stable."""
    size = path.stat().st_size
    time.sleep(settle)
    return size > 0 and path.stat().st_size == size


def caption(path):
    if m := NAME.match(path.name):
        place = m["place"].replace("_", " ").title()
        day = datetime.strptime(m["date"], "%Y-%m-%d")
        return f"{place} meteogram, HRRR {m['hour']}Z run, {day:%a %b} {day.day}"
    return path.stem


def upload(path, channel, comment):
    """Slack's current upload flow (files.upload is retired):
    get an upload URL, send the bytes there, then share the file to the channel."""
    data = path.read_bytes()
    ticket = slack("files.getUploadURLExternal", filename=path.name, length=len(data))
    r = requests.post(ticket["upload_url"], files={"file": (path.name, data, "image/png")}, timeout=60)
    r.raise_for_status()
    files = json.dumps([{"id": ticket["file_id"], "title": path.stem}])
    slack("files.completeUploadExternal", post=True, files=files, channel_id=channel, initial_comment=comment)


def main():
    load_env(HERE / ".env")
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--file", type=Path, help="post this image instead of today's")
    p.add_argument("--no-wait", action="store_true", help="don't wait for today's image")
    p.add_argument("--wait-until", default="15:00", help="local HH:MM to give up waiting (default 15:00)")
    p.add_argument("--dry-run", action="store_true", help="print what would be posted, post nothing")
    args = p.parse_args()

    folder = Path(os.environ.get("METEOGRAM_DIR", "~/Desktop/downscaling/maps/meteograms")).expanduser()
    channel = os.environ.get("METEOGRAM_CHANNEL", "")
    if not args.dry_run and not (channel and os.environ.get("SLACK_BOT_TOKEN")):
        sys.exit("Set SLACK_BOT_TOKEN and METEOGRAM_CHANNEL (in .env next to this script).")

    if args.file:
        image = args.file
    else:
        h, m = map(int, args.wait_until.split(":"))
        deadline = datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
        while not (image := todays_image(folder)):
            if args.no_wait or datetime.now() >= deadline:
                log(f"no image for today's 12Z run in {folder}; nothing posted")
                sys.exit(1)
            log(f"today's image not ready yet; checking again in {POLL_SECONDS // 60} min")
            time.sleep(POLL_SECONDS)
        last = STATE_FILE.read_text().strip() if STATE_FILE.exists() else ""
        if image.name == last:
            log(f"{image.name} was already posted; nothing to do")
            return
        if not finished_writing(image):
            time.sleep(30)

    comment = caption(image)
    if args.dry_run:
        log(f"[dry run] would post {image} to {channel or '<METEOGRAM_CHANNEL>'} with: {comment!r}")
        return
    upload(image, channel, comment)
    log(f"posted {image.name} to {channel}")
    if not args.file:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(image.name + "\n")


if __name__ == "__main__":
    main()
