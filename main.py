"""Fun-facts Shorts bot v2: two cartoon characters act out a fact-checked dialogue.
Gemini (script + fact-check) + Edge-TTS (voices) + Pixabay (footage) + animate.py (characters) + FFmpeg + YouTube API.
PUBLISH_MODE=live  -> upload private and schedule it to go public at the next slot (scheduled runs use this)
PUBLISH_MODE=test  -> upload PRIVATE with a [TEST] title, no schedule, history untouched (default if unset)"""
import json, os, pathlib, random, re, subprocess, tempfile, time
from datetime import datetime, timedelta, timezone

import numpy as np
import requests

import animate
import learn

ROOT = pathlib.Path(__file__).parent
HISTORY = ROOT / "history.json"
DEFAULT_VOICE = "en-US-AndrewNeural"        # known-good fallback if a character voice fails

# Publish slots in UTC. 03:00 UTC = 11:00 AM Philippines, 11:00 UTC = 7:00 PM Philippines.
SLOTS_UTC = [(3, 0), (11, 0)]

OUTRO = "Subscribe for more mind-blowing fun facts!"
MAX_SECONDS = 40.0          # videos may run up to 40 seconds


def has_outro(text):
    t = text.lower().replace("mind blowing", "mind-blowing")
    return "subscribe for more mind-blowing fun facts" in t


def ensure_outro(lines):
    """Guarantee that the LAST spoken line is the sign-off, whatever the model wrote."""
    lines = [dict(ln) for ln in lines]
    if not has_outro(lines[-1]["text"]):
        lines.append({"who": "B" if lines[-1]["who"] == "A" else "A", "text": OUTRO})
    return lines


CATEGORIES = {
    "ANIMALS": "weird and funny animal facts (strange habits, odd bodies, surprising abilities)",
    "FOOD": "quirky food and drink facts (odd origins, surprising ingredients, funny history of snacks)",
    "BODY": "weird but harmless facts about the human body and brain",
    "SPACE": "fun, jaw-dropping space facts that are easy to picture",
    "TECH & GAMES": "fun facts about gadgets, the internet and video games (odd origins, accidents, surprising firsts)",
    "HISTORY": "weird-but-true, light-hearted historical facts (funny laws, odd inventions, strange coincidences)",
    "WORDS": "fun facts about words, names and languages (odd origins, surprising meanings)",
    "EARTH": "fun facts about nature, weather and places (extreme, odd or surprising, nothing tragic)",
    "EVERYDAY": "secrets behind everyday objects and habits (why things look or work the way they do)",
    "MYTH BUSTED": "popular beliefs that are actually wrong, with the verified truth",
}
FORMATS = ["One mind-blowing fact", "Three mind-blowing facts about one thing", "Fact or myth?",
           "The shocking reason behind an everyday thing", "Hidden fact about something you use daily"]

GEMINI_KEY = os.environ["GEMINI_API_KEY"]
# Tried in order; if Google retires one, the next is used
MODELS = ["gemini-flash-latest", "gemini-3.5-flash-lite", "gemini-3.5-flash"]
PIXABAY_KEY = os.environ["PIXABAY_API_KEY"]


def run(cmd):
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: " + r.stderr[-400:].decode("utf-8", "ignore"))
    return r


def probe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True)
    return float(out.stdout.strip())


# ---------------------------------------------------------------- history
def load_history():
    raw = json.loads(HISTORY.read_text())
    if isinstance(raw, list):
        raw = {"count": len(raw), "titles": raw}
    raw.setdefault("count", 0)
    raw.setdefault("titles", [])
    raw.setdefault("videos", [])
    return raw


def save_history(h):
    h["titles"] = h["titles"][-300:]
    h["videos"] = h["videos"][-300:]
    HISTORY.write_text(json.dumps(h, indent=1))


# ---------------------------------------------------------------- Gemini
def call_gemini(prompt, required):
    """Call Gemini (trying each model in MODELS) and return parsed JSON containing all `required` keys."""
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    for model in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_KEY}"
        for attempt in range(2):
            try:
                r = requests.post(url, json=body, timeout=90)
                r.raise_for_status()
                parts = r.json()["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                data = json.loads(re.sub(r"^```json|```$", "", text.strip()))
                assert all(data.get(k) for k in required)
                print("Used model:", model)
                return data
            except Exception as e:
                print(f"Gemini retry ({model}):", str(e)[:200])
                time.sleep(2 * (attempt + 1))
    raise RuntimeError("Gemini failed")


def validate_draft(data):
    lines = data["lines"]
    assert isinstance(lines, list) and 6 <= len(lines) <= 13, "line count"
    for ln in lines:
        assert ln.get("who") in ("A", "B") and str(ln.get("text", "")).strip(), "bad line"
    assert {"A", "B"} <= {ln["who"] for ln in lines}, "needs both characters"
    words = sum(len(ln["text"].split()) for ln in lines)
    assert 70 <= words <= 100, f"word count {words}"
    assert len(data["search_terms"]) >= 4, "search terms"


def generate_content(category, fmt, names, past_titles, insight):
    a, b = animate.CAST[names[0]], animate.CAST[names[1]]
    prompt = f"""You write dialogue for a YouTube Shorts channel of MIND-BLOWING FUN FACTS: true facts so surprising that people say
\"no way, that can't be true\" and immediately send it to a friend. Two friends are chatting about a fact one of them just learned. It must sound like a real conversation between two people, NOT a presentation.
AUDIENCE: viewers aged 13-35 from around the world (English). Casual, quick, playful and funny, never childish and never formal.
CATEGORY: {CATEGORIES[category]}. FORMAT: {fmt}.
HOSTS: A = {names[0]} ({a['persona']}). B = {names[1]} ({b['persona']}). Their lines must fit their personalities.
THE FACT: silently think of 5 candidate facts, then choose the ONE that is the most mind-blowing AND that you are completely
sure is true. (Three short facts for the "Three mind-blowing facts" format.) What makes a fact mind-blowing: it contradicts
common sense, shows a scale people can't picture, or reveals something strange about something familiar.
It must be playful and easy to picture: something a 15-year-old and a 40-year-old would both love.
State it plainly and concretely. Prefer strange and funny over serious. Keep any explanation to one vivid comparison.
Skip heavy topics (war, disasters, disease, death, politics), unsolved mysteries, theories, and dry technical lectures.
NEVER use popular fake facts, such as: we only use 10% of our brain, goldfish have a 3-second memory, the Great Wall is
visible from space, bulls hate red, lightning never strikes twice, or anything you've seen only on viral posts.
HOW IT MUST SOUND (very important):
- Real spoken English: contractions, short reactions ("wait, what?", "no way", "okay, that's actually insane", "right?"),
  a thought cut off with a dash, light teasing. At most one joke per two lines.
- Vary line length: some lines are 2-4 words, others up to about 18 words.
- Each host reacts to what was just said. They never just take turns reading facts, never repeat each other's words back,
  and not every line ends with a question.
- Line 1 is the hook: it states the surprising fact, or a curious tease of it, within 3 seconds.
- After the hook: the reveal, then a simple explanation with one vivid comparison, then ONE more surprising detail or twist,
  then a quick natural reaction.
- The LAST line, said by one host, must be exactly: Subscribe for more mind-blowing fun facts!
  Don't say 'follow' or 'subscribe' anywhere else.
- NEVER use: "Did you know", "Fun fact", "Buckle up", "Let's dive in", "mind-blowing", "game changer", "Welcome", "In today's video".
  Avoid textbook phrasing like "This phenomenon is caused by".
- Punctuation drives the voice: commas and dashes for pauses, "..." rarely, "?" and "!" only where a person really would.
Write 7-11 lines, 80-95 words in total including the last line (about 32-38 seconds spoken, never more than 100 words).
{insight}
ACCURACY AND SAFETY RULES (very important):
- Only well-established facts found in encyclopedias or major science/history sources.
- Avoid exact numbers and dates unless you are certain; otherwise say "about" or "roughly".
- Never present speculation as fact. No conspiracy theories.
- Nothing graphic, sexual, political or medical advice. No jokes about groups of people.
Do NOT reuse these topics: {past_titles[-40:]}
Return ONLY JSON with keys:
"title" (max 60 chars; a bold but truthful tease that makes people need to know more),
"fact" (the core fact in one plain sentence),
"hook" (3-7 words of on-screen text for the first 2 seconds, no emojis),
"lines" (list of {{"who": "A" or "B", "text": "..."}}),
"search_terms" (list of 12 GENERIC stock-footage phrases in story order, 1-3 words each, e.g. "ocean waves",
"night sky", "city traffic", "brain scan". Never names of people, places, brands or very specific objects),
"hashtags" (list of 4 lowercase words without #)."""
    data = call_gemini(prompt, ["title", "hook", "lines", "search_terms", "fact"])
    validate_draft(data)
    data["lines"] = ensure_outro(data["lines"])
    return data


def fact_check(data):
    """Second pass: verify and correct the dialogue. Returns corrected data, or None if it can't be trusted."""
    script = "\n".join(f"{ln['who']}: {ln['text']}" for ln in data["lines"])
    prompt = f"""You are a strict fact-checker for a short educational video performed as a dialogue.
Title: {data['title']}
Core fact: {data['fact']}
Dialogue:
{script}
First judge the core fact itself: if it is a popular myth, an exaggeration, or you are not confident it is true,
return verdict "fail". Then check every factual claim against well-established knowledge. Fix anything wrong. If you are not fully sure of a precise
number or date, soften it with "about" or "roughly", or remove it. Delete any claim you cannot verify and any speculation
stated as fact. Keep the same speakers, the same number of lines, the hook in line 1, the last line exactly as written, the jokes, and the natural spoken tone
(contractions, reactions). Do not make it formal and do not add new claims.
Return ONLY JSON with keys:
"verdict" ("pass" if the corrected dialogue is accurate, "fail" if the core premise is false or cannot be fixed),
"title" (corrected title, max 60 chars),
"lines" (list of {{"who": "A" or "B", "text": "..."}} in the same order),
"issues" (list of short strings: what you changed)."""
    try:
        res = call_gemini(prompt, ["verdict", "title", "lines"])
        assert len(res["lines"]) == len(data["lines"]), "line count changed"
        assert all(n["who"] == o["who"] for n, o in zip(res["lines"], data["lines"])), "speakers changed"
    except Exception as e:
        print("Fact-check unavailable:", e)
        return None
    print("Fact-check verdict:", res.get("verdict"), "| changes:", res.get("issues"))
    if str(res["verdict"]).lower() != "pass":
        return None
    out = dict(data)
    out["title"], out["lines"] = res["title"], ensure_outro(res["lines"])
    validate_draft(out)
    return out


# ---------------------------------------------------------------- audio
def tts_line(text, voice, rate, out, d, fallback=DEFAULT_VOICE):
    src = d / (out.stem + ".txt")
    src.write_text(text)
    last = None
    for v in (voice, voice, fallback, DEFAULT_VOICE):
        try:
            run(["edge-tts", "--voice", v, f"--rate={rate}", "--file", str(src), "--write-media", str(out)])
            return
        except Exception as e:
            last = e
            print(f"TTS retry ({v}):", str(e)[:200])
            time.sleep(2)
    raise RuntimeError(f"TTS failed: {last}")


def pause_after(text):
    """Natural gaps: quick reactions follow fast, questions and long statements get a beat."""
    t = text.strip()
    if len(t.split()) <= 4:
        return 0.12
    if t.endswith(("?", "...", "\u2014")):
        return 0.34
    if t.endswith("!"):
        return 0.2
    return 0.26


def build_audio(lines, names, d):
    """One TTS clip per line (each character has their own voice), joined with short gaps and loudness-normalized."""
    files, durs = [], []
    for i, ln in enumerate(lines):
        spec = animate.CAST[names[0 if ln["who"] == "A" else 1]]
        f = d / f"line{i}.mp3"
        tts_line(ln["text"], spec["voice"], spec["rate"], f, d, spec.get("fallback", DEFAULT_VOICE))
        files.append(f)
        durs.append(probe_duration(f))
    n = len(files)
    gaps = [pause_after(ln["text"]) for ln in lines]
    inputs = [x for f in files for x in ("-i", str(f))]
    fc = "".join(f"[{i}:a]apad=pad_dur={gaps[i]}[a{i}];" for i in range(n))
    est = sum(durs) + sum(gaps)
    tempo = 1.0 if est <= MAX_SECONDS - 1.0 else min(est / (MAX_SECONDS - 1.5), 1.15)
    if tempo > 1.001:
        print(f"Voices run {est:.1f}s; speeding up x{tempo:.3f} to stay under {MAX_SECONDS:.0f}s")
    fc += "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1" + (f",atempo={tempo:.4f}" if tempo > 1.001 else "") + ",loudnorm=I=-16:TP=-1.5:LRA=11[out]"
    voice = d / "voice.wav"
    run(["ffmpeg", "-y", *inputs, "-filter_complex", fc, "-map", "[out]", "-ar", "44100", "-ac", "1", str(voice)])
    total = probe_duration(voice)
    scale = total / est
    timeline, t = [], 0.0
    for ln, dur, gap in zip(lines, durs, gaps):
        timeline.append({"slot": 0 if ln["who"] == "A" else 1, "start": t * scale, "end": (t + dur) * scale})
        t += dur + gap
    return voice, total, timeline


def make_chunks(timeline, lines, max_words=5):
    """Short caption chunks timed across each spoken line."""
    chunks = []
    for tl, ln in zip(timeline, lines):
        groups, cur = [], []
        for w in ln["text"].split():
            cur.append(w)
            if len(cur) >= max_words or (len(cur) >= 3 and w[-1] in ".,?!;:"):
                groups.append(cur)
                cur = []
        if cur:
            if groups and len(cur) < 2:
                groups[-1] += cur
            else:
                groups.append(cur)
        wts = [len(" ".join(g)) + 3 for g in groups]
        t, span = tl["start"], tl["end"] - tl["start"]
        for g, wt in zip(groups, wts):
            dur = span * wt / sum(wts)
            chunks.append({"slot": tl["slot"], "start": t, "end": t + dur, "text": " ".join(g)})
            t += dur
    return chunks


# ---------------------------------------------------------------- footage
def fetch_clip(term, path):
    r = requests.get("https://pixabay.com/api/videos/",
                     params={"key": PIXABAY_KEY, "q": term, "per_page": 20, "safesearch": "true"}, timeout=30)
    r.raise_for_status()
    hits = r.json().get("hits", [])
    random.shuffle(hits)
    for h in hits:
        for size in ("large", "medium"):
            f = h["videos"].get(size)
            if f and f.get("url") and 0 < f["width"] <= 2560:
                path.write_bytes(requests.get(f["url"], timeout=180).content)
                return True
    return False


def build_background(terms, duration, d):
    clips = []
    for t in terms:
        p = d / f"raw{len(clips)}.mp4"
        try:
            if fetch_clip(t, p):
                clips.append(p)
        except Exception as e:
            print("Clip skipped:", t, str(e)[:120])
    if not clips:
        raise RuntimeError("No footage found")
    seg = duration / len(clips)
    parts = []
    for i, c in enumerate(clips):
        out = d / f"seg{i}.mp4"
        run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(c), "-t", f"{seg:.3f}", "-an",
             "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1,eq=saturation=1.2",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", str(out)])
        parts.append(out)
    (d / "list.txt").write_text("".join(f"file '{p}'\n" for p in parts))
    bg = d / "bg.mp4"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(d / "list.txt"), "-c", "copy", str(bg)])
    return bg


# ---------------------------------------------------------------- quality control
def qc_check(path):
    """Hard checks; any problem blocks the upload."""
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height",
                          "-show_entries", "format=duration", "-of", "json", str(path)], capture_output=True, text=True).stdout
    info = json.loads(out)
    vid = [s for s in info["streams"] if s["codec_type"] == "video"]
    aud = [s for s in info["streams"] if s["codec_type"] == "audio"]
    dur = float(info["format"]["duration"])
    problems = []
    if not vid or (vid[0]["width"], vid[0]["height"]) != (1080, 1920):
        problems.append("resolution is not 1080x1920")
    if not aud:
        problems.append("no audio track")
    if not 15 <= dur <= MAX_SECONDS + 0.5:
        problems.append(f"duration {dur:.1f}s outside 15-{MAX_SECONDS + 0.5:.1f}s")
    vd = subprocess.run(["ffmpeg", "-i", str(path), "-af", "volumedetect", "-vn", "-f", "null", "-"],
                        capture_output=True, text=True).stderr
    m = re.search(r"mean_volume: (-?[\d.]+) dB", vd)
    if not m or float(m.group(1)) < -40:
        problems.append("audio too quiet")
    return problems, dur


# ---------------------------------------------------------------- publishing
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


def upload(video, data, live, publish_at, category):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    creds = Credentials(None, refresh_token=os.environ["YT_REFRESH_TOKEN"],
                        client_id=os.environ["YT_CLIENT_ID"], client_secret=os.environ["YT_CLIENT_SECRET"],
                        token_uri="https://oauth2.googleapis.com/token",
                        scopes=["https://www.googleapis.com/auth/youtube.upload"])
    yt = build("youtube", "v3", credentials=creds)
    tags = [h.strip("#") for h in data["hashtags"]] + ["mindblowing", "funfacts", "shorts", "facts"]
    hashtags = " ".join("#" + t for t in tags[:4]) + " #Shorts"
    desc = (f"{data['lines'][0]['text']}\n\nSubscribe for more mind-blowing fun facts!\n\n"
            f"Script written with AI assistance. Voices and characters are synthetic.\n\n{hashtags}")
    title = data["title"][:88] + " #Shorts"
    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": False}
    if live:
        status["publishAt"] = publish_at.strftime("%Y-%m-%dT%H:%M:%SZ")
        print("Scheduled to go public at (UTC):", publish_at.isoformat())
    else:
        title = "[TEST] " + title
        print("TEST MODE: uploading as PRIVATE, no schedule.")
    body = {"snippet": {"title": title, "description": desc, "tags": tags, "categoryId": "27"}, "status": status}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(video), chunksize=-1, resumable=True))
    resp, attempt = None, 0
    while resp is None:
        try:
            _, resp = req.next_chunk()
        except HttpError as e:
            if e.resp.status in (500, 502, 503, 504) and attempt < 4:
                time.sleep(5 * 2 ** attempt)
                attempt += 1
                continue
            raise
    print("Uploaded:", "https://youtube.com/shorts/" + resp["id"])
    return resp["id"]


# ---------------------------------------------------------------- main
def main():
    live = os.environ.get("PUBLISH_MODE", "test").strip().lower() == "live"
    print("PUBLISH_MODE:", "LIVE" if live else "TEST (private)")
    history = load_history()
    learn.refresh_stats(history)
    print(learn.report(history))
    recent = history["videos"][-2:]
    category = learn.pick(history, "category", list(CATEGORIES), avoid=[v.get("category") for v in recent])
    fmt = learn.pick(history, "format", FORMATS, avoid=[v.get("format") for v in recent[-1:]])
    names = [random.choice(animate.MALE), random.choice(animate.FEMALE)]
    random.shuffle(names)
    print(f"Category: {category} | Format: {fmt} | Cast: {names}")
    insight = learn.insights(history)

    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        data = None
        for attempt in range(3):
            try:
                draft = generate_content(category, fmt, names, history["titles"], insight)
            except Exception as e:
                print(f"Draft {attempt + 1} invalid:", str(e)[:200])
                continue
            print(f"Draft {attempt + 1}:", draft["title"])
            checked = fact_check(draft)
            if not checked:
                continue
            voice, duration, timeline = build_audio(checked["lines"], names, d)
            if duration > MAX_SECONDS + 0.5:
                print(f"Script too long ({duration:.1f}s); trying a new one.")
                continue
            data = checked
            break
        if not data:
            raise RuntimeError("No script passed validation, the fact-check and the length limit; skipping this post")
        print("Topic:", data["title"])
        raw = run(["ffmpeg", "-v", "error", "-i", str(voice), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"]).stdout
        pcm = np.frombuffer(raw, dtype=np.int16)
        bg = build_background(data["search_terms"], duration, d)
        chunks = make_chunks(timeline, data["lines"])
        final = d / "final.mp4"
        animate.render(bg, voice, pcm, 16000, duration, timeline, chunks, names, data["hook"], f"MIND-BLOWING: {category}",
                       OUTRO.rstrip("!"), final, d / "render.log", end_start=timeline[-1]["start"])
        problems, dur = qc_check(final)
        if problems:
            raise RuntimeError("Quality control failed, not uploading: " + "; ".join(problems))
        print(f"QC passed ({dur:.1f}s, 1080x1920).")
        publish_at = next_publish_time() if live else None
        vid = upload(final, data, live, publish_at, category)

    if live:
        history["count"] += 1
        history["titles"].append(data["title"])
        history["videos"].append({"id": vid, "published": publish_at.isoformat(), "category": category,
                                  "format": fmt, "cast": names, "title": data["title"], "hook": data["hook"], "fact": data.get("fact", ""),
                                  "duration": round(dur, 1)})
        save_history(history)
    else:
        print("Test mode: history not changed.")


if __name__ == "__main__":
    main()
