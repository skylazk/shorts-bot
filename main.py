"""Free YouTube Shorts bot: Gemini (script) + Edge-TTS (voice) + Pixabay (footage) + FFmpeg + YouTube API."""
import json, os, pathlib, random, re, subprocess, tempfile, requests

ROOT = pathlib.Path(__file__).parent
HISTORY = ROOT / "history.json"
VOICE = "en-US-AndrewNeural"

# Evergreen niches that reliably get views as faceless Shorts
NICHES = [
    "mind-blowing space facts",
    "weird human psychology facts",
    "unsolved historical mysteries",
    "surprising human body facts",
    "dark ocean and deep sea facts",
    "money and productivity tips that most people don't know",
]

GEMINI_KEY = os.environ["GEMINI_API_KEY"]
# Tried in order; if Google retires one, the next is used
MODELS = ["gemini-flash-latest", "gemini-3.5-flash-lite", "gemini-3.5-flash"]
PIXABAY_KEY = os.environ["PIXABAY_API_KEY"]


def run(cmd):
    subprocess.run(cmd, check=True, capture_output=True)


def load_history():
    return json.loads(HISTORY.read_text())


def generate_content(niche, past_titles):
    prompt = f"""You write viral YouTube Shorts scripts. Niche: {niche}.
Write ONE new script, 85-105 words (about 35-45 seconds spoken).
Rules: first sentence is a strong curiosity hook, short punchy sentences, accurate facts only,
end with a one-line twist or a question that invites comments. No emojis, no stage directions.
Do NOT reuse these topics: {past_titles[-40:]}
Return ONLY JSON with keys:
"title" (max 70 chars, curiosity-driven),
"script" (the narration text),
"search_terms" (list of 6 short, concrete stock-footage search phrases, in story order, e.g. "galaxy stars", "ocean waves"),
"hashtags" (list of 4 lowercase words without #)."""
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
                assert data["title"] and data["script"] and len(data["search_terms"]) >= 3
                print("Used model:", model)
                return data
            except Exception as e:
                print(f"Gemini retry ({model}):", e)
    raise RuntimeError("Gemini failed")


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


def build_video(terms, duration, d):
    clips = []
    for t in terms:
        p = d / f"raw{len(clips)}.mp4"
        if fetch_clip(t, p):
            clips.append(p)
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
    final = d / "final.mp4"
    run(["ffmpeg", "-y", "-i", str(d / "silent.mp4"), "-i", str(d / "voice.mp3"),
         "-vf", f"subtitles={d / 'subs.srt'}:force_style='{style}'",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-shortest", str(final)])
    return final


def upload(video, data):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    creds = Credentials(None, refresh_token=os.environ["YT_REFRESH_TOKEN"],
                        client_id=os.environ["YT_CLIENT_ID"], client_secret=os.environ["YT_CLIENT_SECRET"],
                        token_uri="https://oauth2.googleapis.com/token",
                        scopes=["https://www.googleapis.com/auth/youtube.upload"])
    yt = build("youtube", "v3", credentials=creds)
    tags = [h.strip("#") for h in data["hashtags"]] + ["shorts", "facts"]
    desc = data["script"].split(".")[0] + ".\n\n" + " ".join("#" + t for t in tags[:4]) + " #Shorts"
    body = {"snippet": {"title": (data["title"][:90] + " #Shorts")[:100], "description": desc,
                        "tags": tags, "categoryId": "27"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(video), chunksize=-1, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    print("Uploaded:", "https://youtube.com/shorts/" + resp["id"])


def main():
    history = load_history()
    data = generate_content(random.choice(NICHES), history)
    print("Topic:", data["title"])
    with tempfile.TemporaryDirectory() as tmp:
        d = pathlib.Path(tmp)
        dur = make_voice(data["script"], d)
        video = build_video(data["search_terms"], dur, d)
        upload(video, data)
    history.append(data["title"])
    HISTORY.write_text(json.dumps(history[-200:], indent=1))


if __name__ == "__main__":
    main()
