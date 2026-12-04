"""Free YouTube Shorts bot, 'Unsolved' mystery series.
Gemini (script + fact-check) + Edge-TTS (voice) + Pixabay (footage) + FFmpeg + YouTube API."""
import json, os, pathlib, random, re, subprocess, tempfile, textwrap, requests

ROOT = pathlib.Path(__file__).parent
HISTORY = ROOT / "history.json"
VOICE = "en-US-AndrewNeural"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SERIES = "Unsolved"

# One niche = one clear channel identity. Sub-topics rotate so videos don't repeat.
TOPICS = [
    "ships and planes that vanished without a trace",
    "mysterious radio signals, sounds and transmissions",
    "ancient artifacts and structures nobody can fully explain",
    "undeciphered manuscripts, codes and lost languages",
    "lost treasures and legendary missing cities",
    "unexplained natural phenomena and strange places on Earth",
    "famous disappearances and escapes that were never solved",
    "historic mysteries from ancient civilizations",
]

GEMINI_KEY = os.environ["GEMINI_API_KEY"]
# Tried in order; if Google retires one, the next is used
MODELS = ["gemini-flash-latest", "gemini-3.5-flash-lite", "gemini-3.5-flash"]
PIXABAY_KEY = os.environ["PIXABAY_API_KEY"]


def run(cmd):
    subprocess.run(cmd, check=True, capture_output=True)


def load_history():
    raw = json.loads(HISTORY.read_text())
    if isinstance(raw, list):  # old format
        return {"count": len(raw), "titles": raw}
    return raw


def call_gemini(prompt, required):
    """Call Gemini (trying each model in MODELS) and return parsed JSON containing all `required` keys."""
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    for model in MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={GEMINI_KEY}"
        for _ in range(2):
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
                print(f"Gemini retry ({model}):", e)
    raise RuntimeError("Gemini failed")


def generate_content(topic, past_titles):
    prompt = f"""You write scripts for a YouTube Shorts series called "{SERIES}": real, well-documented mysteries
and unexplained historical events, told for a general audience. Today's sub-topic: {topic}.
Write ONE new script of 60-80 words (about 25-32 seconds spoken).
STYLE: sentence 1 is a gripping hook that raises a question. Short punchy sentences. Build tension, then end
with an unanswered question whose wording flows naturally back into sentence 1, so the video feels like a loop.
No emojis, no stage directions, no "like and subscribe".
ACCURACY AND SAFETY RULES (very important):
- Only real, widely documented cases found in encyclopedias or major history/science sources.
- Present theories as theories: "investigators believe", "one theory suggests". Never claim anything supernatural happened.
- Avoid exact numbers and dates unless you are certain; otherwise use "about" or "roughly".
- Non-graphic only. No murders, serial killers, gore, or tragedies involving private victims. No conspiracy theories.
Do NOT reuse these topics: {past_titles[-40:]}
Return ONLY JSON with keys:
"title" (max 60 chars, curiosity-driven but truthful),
"hook" (3-7 words of on-screen text for the first 2 seconds, plain text),
"script" (the narration),
"search_terms" (list of 8 GENERIC visual stock-footage phrases in story order, 1-3 words each, things that exist
in any stock library, e.g. "foggy ocean", "old ship", "dark forest", "night sky", "ancient ruins", "desert wind".
Never use names of people, places, brands or very specific objects),
"hashtags" (list of 4 lowercase words without #)."""
    return call_gemini(prompt, ["title", "hook", "script", "search_terms"])


def fact_check(data):
    """Second pass: verify and correct the script. Returns corrected data, or None if it can't be trusted."""
    prompt = f"""You are a strict fact-checker for a short educational video about a real mystery.
Title: {data['title']}
Script: {data['script']}
Check every factual claim against well-established knowledge. Fix anything wrong. If you are not fully sure of a
precise number or date, soften it with "about" or "roughly", or remove it. Delete any claim you cannot verify and
any speculation stated as fact. Make sure theories are labeled as theories and nothing is graphic.
Keep the same hook (first sentence), the looping final question, the tone and 55-80 word length. Do not add new claims.
Return ONLY JSON with keys:
"verdict" ("pass" if the corrected script is accurate, "fail" if the core premise is false or cannot be fixed),
"title" (corrected title, max 60 chars), "script" (corrected script), "issues" (list of short strings: what you changed)."""
    try:
        res = call_gemini(prompt, ["verdict", "title", "script"])
    except Exception as e:
        print("Fact-check unavailable:", e)
        return None
    print("Fact-check verdict:", res.get("verdict"), "| changes:", res.get("issues"))
    if str(res["verdict"]).lower() != "pass":
        return None
    out = dict(data)
    out["title"], out["script"] = res["title"], res["script"]
    return out


def make_voice(script, d):
    (d / "script.txt").write_text(script)
    run(["edge-tts", "--voice", VOICE, "--rate=+8%", "--file", str(d / "script.txt"),
         "--write-media", str(d / "voice.mp3"), "--write-subtitles", str(d / "subs.vtt")])
    run(["ffmpeg", "-y", "-i", str(d / "subs.vtt"), str(d / "subs.srt")])
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(d / "voice.mp3")], capture_output=True, text=True)
    return float(out.stdout.strip())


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


def overlay(d, name, text, size, y, enable):
    """drawtext filter with wrapped text read from a file (avoids escaping problems)."""
    (d / name).write_text(textwrap.fill(text, 18))
    return (f"drawtext=fontfile={FONT}:textfile={d / name}:expansion=none:fontsize={size}:"
            f"fontcolor=white:borderw=6:bordercolor=black:line_spacing=12:"
            f"x=(w-text_w)/2:y={y}:enable='{enable}'")


def build_video(terms, duration, hook, end_text, d):
    clips = []
    for t in terms:
        p = d / f"raw{len(clips)}.mp4"
        try:
            if fetch_clip(t, p):
                clips.append(p)
        except Exception as e:
            print("Clip skipped:", t, e)
    if not clips:
        raise RuntimeError("No footage found")
    seg = duration / len(clips)
    parts = []
    for i, c in enumerate(clips):
        out = d / f"seg{i}.mp4"
        run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", str(c), "-t", f"{seg:.2f}", "-an",
             "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", str(out)])
        parts.append(out)
    (d / "list.txt").write_text("".join(f"file '{p}'\n" for p in parts))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(d / "list.txt"), "-c", "copy", str(d / "silent.mp4")])
    style = "FontSize=17,Bold=1,Outline=2,Shadow=1,Alignment=2,MarginV=70,PrimaryColour=&H00FFFFFF"
    vf = ",".join([
        f"subtitles={d / 'subs.srt'}:force_style='{style}'",
        overlay(d, "hook.txt", hook.upper(), 64, "h*0.14", "lt(t,2.5)"),
        overlay(d, "end.txt", end_text, 56, "h*0.14", f"gte(t,{max(duration - 2.5, 1):.2f})"),
    ])
    final = d / "final.mp4"
    run(["ffmpeg", "-y", "-i", str(d / "silent.mp4"), "-i", str(d / "voice.mp3"), "-vf", vf,
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-shortest", str(final)])
    return final


def upload(video, data, number):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    creds = Credentials(None, refresh_token=os.environ["YT_REFRESH_TOKEN"],
                        client_id=os.environ["YT_CLIENT_ID"], client_secret=os.environ["YT_CLIENT_SECRET"],
                        token_uri="https://oauth2.googleapis.com/token",
                        scopes=["https://www.googleapis.com/auth/youtube.upload"])
    yt = build("youtube", "v3", credentials=creds)
    tags = [h.strip("#") for h in data["hashtags"]] + ["shorts", "mystery", "unsolved", "history"]
    hashtags = " ".join("#" + t for t in tags[:4]) + " #Shorts"
    desc = (f"{data['script'].split('.')[0].strip()}.\n\n"
            f"Follow for the next case: {SERIES} #{number + 1}\n\n{hashtags}")
    suffix = f" | {SERIES} #{number} #Shorts"
    title = data["title"][: 100 - len(suffix)] + suffix
    body = {"snippet": {"title": title, "description": desc, "tags": tags, "categoryId": "27"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(video), chunksize=-1, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    print("Uploaded:", "https://youtube.com/shorts/" + resp["id"])


def main():
    history = load_history()
    number = history["count"] + 1
    data = None
    for attempt in range(3):
        draft = generate_content(random.choice(TOPICS), history["titles"])
        print(f"Draft {attempt + 1}:", draft["title"])
        data = fact_check(draft)
        if data:
            break
    if not data:
        raise RuntimeError("No script passed the fact-check; skipping this post")
    print("Topic:", data["title"])
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        dur = make_voice(data["script"], d)
        video = build_video(data["search_terms"], dur, data["hook"], f"Follow for {SERIES} #{number + 1}", d)
        upload(video, data, number)
    history["count"] = number
    history["titles"] = (history["titles"] + [data["title"]])[-200:]
    HISTORY.write_text(json.dumps(history, indent=1))


if __name__ == "__main__":
    main()
