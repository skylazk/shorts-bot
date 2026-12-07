"""Simple, honest feedback loop: read public stats of past videos, find which categories/formats do better,
and nudge future choices toward them while always keeping exploration. Needs a free YouTube API key (YT_API_KEY).
Without the key the bot still works; choices are just random."""
import math, os, random, requests
from datetime import datetime, timezone

MIN_VIDEOS = 3          # a category/format needs at least this many measured videos before it can move the weights
MIN_AGE_DAYS = 2        # stats of brand-new videos are too noisy
EXPLORE = 0.35          # share of choices that stay uniformly random, so new ideas keep getting tested


def _now():
    return datetime.now(timezone.utc)


def _age_days(v):
    try:
        return (_now() - datetime.fromisoformat(v["published"])).total_seconds() / 86400
    except Exception:
        return 0.0


def refresh_stats(history, log=print):
    """Fetch views/likes/comments (public data) for videos older than MIN_AGE_DAYS. Never raises."""
    key = os.environ.get("YT_API_KEY", "").strip()
    vids = [v for v in history.get("videos", []) if v.get("id") and _age_days(v) >= MIN_AGE_DAYS
            and (not v.get("stats") or _age_days(v) < 30)]
    if not key or not vids:
        log("Stats refresh skipped (no API key or no videos old enough).")
        return
    try:
        for i in range(0, len(vids), 50):
            batch = vids[i:i + 50]
            r = requests.get("https://www.googleapis.com/youtube/v3/videos",
                             params={"part": "statistics", "id": ",".join(v["id"] for v in batch), "key": key},
                             timeout=30)
            r.raise_for_status()
            by_id = {it["id"]: it.get("statistics", {}) for it in r.json().get("items", [])}
            for v in batch:
                s = by_id.get(v["id"])
                if s:
                    v["stats"] = {"views": int(s.get("viewCount", 0)), "likes": int(s.get("likeCount", 0)),
                                  "comments": int(s.get("commentCount", 0)), "at": _now().isoformat()}
        log(f"Stats refreshed for {len(vids)} videos.")
    except Exception as e:
        log("Stats refresh failed (continuing without it):", e)


def score(v):
    """Heuristic: views on a log scale plus engagement rate. Subscribers/retention need the Analytics API (later)."""
    s = v.get("stats")
    if not s:
        return None
    views = max(s["views"], 0)
    er = (s["likes"] + 2 * s["comments"]) / max(views, 1)
    return math.log10(1 + views) + 10 * min(er, 0.15)


def _measured(history):
    out = []
    for v in history.get("videos", []):
        sc = score(v)
        if sc is not None and _age_days(v) >= MIN_AGE_DAYS:
            out.append((v, sc))
    return out


def weights(history, key, options):
    """Weight per option: above-average groups get up to 2x, below-average down to 0.5x, with a uniform floor."""
    data = _measured(history)
    if len(data) < MIN_VIDEOS * 2:
        return {o: 1.0 for o in options}
    overall = sum(sc for _, sc in data) / len(data)
    raw = {}
    for o in options:
        grp = [sc for v, sc in data if v.get(key) == o]
        if len(grp) < MIN_VIDEOS:
            raw[o] = 1.0
        else:
            raw[o] = max(0.5, min(2.0, math.exp(sum(grp) / len(grp) - overall)))
    total = sum(raw.values())
    return {o: (1 - EXPLORE) * raw[o] / total + EXPLORE / len(options) for o in options}


def pick(history, key, options, avoid=()):
    pool = [o for o in options if o not in avoid] or list(options)
    w = weights(history, key, pool)
    return random.choices(pool, weights=[w[o] for o in pool])[0]


def insights(history, n=3):
    """Short text for the script prompt: hooks that worked for this channel (to learn the style from, not copy)."""
    data = sorted(_measured(history), key=lambda x: -x[1])
    if len(data) < 6:
        return ""
    good = [v["hook"] for v, _ in data[:n] if v.get("hook")]
    weak = [v["hook"] for v, _ in data[-2:] if v.get("hook")]
    txt = "Hooks that performed well on this channel (learn the style, never copy): " + "; ".join(good) + "."
    if weak:
        txt += " Weaker hooks to avoid: " + "; ".join(weak) + "."
    return txt


def report(history):
    """Plain-text summary printed in the run log."""
    data = _measured(history)
    lines = [f"Measured videos: {len(data)} of {len(history.get('videos', []))}"]
    for key in ("category", "format"):
        groups = {}
        for v, sc in data:
            groups.setdefault(v.get(key, "?"), []).append(sc)
        ranked = sorted(((sum(s) / len(s), k, len(s)) for k, s in groups.items()), reverse=True)
        lines.append(f"By {key}: " + ", ".join(f"{k} {m:.2f} (n={n})" for m, k, n in ranked[:6]))
    return "\n".join(lines)
