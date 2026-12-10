"""Publish slots and the scheduling guard. Standard library only, so it can run before anything is installed.

GitHub's scheduled runs are best-effort: they can start late or be dropped. So the workflow has SEVERAL triggers
before each slot, and this guard makes sure only the first one that actually starts creates the video;
the others see that the slot is already filled and stop in a few seconds."""
import json
import os
import pathlib
from datetime import datetime, timedelta, timezone

# 03:00 UTC = 11:00 AM Philippines, 11:00 UTC = 7:00 PM Philippines
SLOTS_UTC = [(3, 0), (11, 0)]


def next_publish_time(min_lead_minutes=15):
    """Next slot at least `min_lead_minutes` away, so GitHub's start delays don't matter."""
    now = datetime.now(timezone.utc)
    options = []
    for day in (0, 1):
        for h, m in SLOTS_UTC:
            t = (now + timedelta(days=day)).replace(hour=h, minute=m, second=0, microsecond=0)
            if t - now >= timedelta(minutes=min_lead_minutes):
                options.append(t)
    return min(options)


def slot_taken(history, slot, tolerance_s=90):
    videos = history.get("videos", []) if isinstance(history, dict) else []
    for v in videos:
        try:
            t = datetime.fromisoformat(v["published"])
        except Exception:
            continue
        if abs((t - slot).total_seconds()) <= tolerance_s:
            return True
    return False


def should_skip(event, history):
    """Only scheduled runs are guarded; manual runs always go ahead. Returns (skip, slot)."""
    slot = next_publish_time()
    return (event == "schedule" and slot_taken(history, slot)), slot


if __name__ == "__main__":
    try:
        history = json.loads((pathlib.Path(__file__).parent / "history.json").read_text())
    except Exception:
        history = {}
    skip, slot = should_skip(os.environ.get("GITHUB_EVENT_NAME", ""), history)
    print(f"Next slot {slot.isoformat()}: " + ("already filled, nothing to do." if skip else "free, running."))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write(f"skip={'true' if skip else 'false'}\n")
