"""Original cartoon cast + frame renderer. Everything is drawn in code, so there are no third-party art licenses.
Characters talk (mouth follows the audio loudness), bounce, blink, and throw confetti when they start a line."""
import math, random, subprocess, textwrap
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SPR_W, SPR_H = 480, 520
BASELINE = 1500                    # y of the characters' feet (keeps them above Shorts' bottom UI)
SLOT_X = (290, 790)                # left / right character centers
INK = (30, 30, 45)

# Four original characters: look, voice, personality. Two of them star in each video.
CAST = {
    "Zip": dict(shape="blob", body=(255, 214, 10), shade=(235, 165, 0), accent=(255, 110, 150),
                voice="en-US-AriaNeural", rate="+12%",
                persona="hyper-curious and excitable, asks the questions viewers are thinking"),
    "Pip": dict(shape="tall", body=(80, 150, 255), shade=(50, 105, 220), accent=(255, 255, 255),
                voice="en-US-GuyNeural", rate="+8%",
                persona="smug know-it-all professor with dry jokes who explains the science simply"),
    "Mochi": dict(shape="cat", body=(255, 150, 200), shade=(235, 110, 170), accent=(255, 255, 255),
                  voice="en-US-JennyNeural", rate="+10%",
                  persona="sarcastic skeptic who says 'no way' and then gets amazed"),
    "Bolt": dict(shape="robot", body=(80, 220, 140), shade=(40, 175, 100), accent=(40, 60, 90),
                 voice="en-GB-RyanNeural", rate="+8%",
                 persona="deadpan gamer-robot who drops the wildest detail with a straight face"),
}


def _font(size):
    try:
        return ImageFont.truetype(FONT, size)
    except OSError:
        return ImageFont.load_default()


# ---------------------------------------------------------------- sprites
def make_sprite(spec, mouth, blink, ss=2):
    s = ss
    w, h = SPR_W * s, SPR_H * s
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = w // 2
    body, shade, acc = spec["body"], spec["shade"], spec["accent"]
    shape = spec["shape"]
    lw = 8 * s

    if shape == "blob":
        box = [cx - 190 * s, h - 400 * s, cx + 190 * s, h - 45 * s]
    elif shape == "tall":
        box = [cx - 135 * s, h - 505 * s, cx + 135 * s, h - 45 * s]
    elif shape == "cat":
        box = [cx - 200 * s, h - 350 * s, cx + 200 * s, h - 45 * s]
    else:
        box = [cx - 165 * s, h - 430 * s, cx + 165 * s, h - 55 * s]
    top, bot = box[1], box[3]
    fy = top + int((bot - top) * 0.42)          # face height
    eye_dx = 62 * s if shape != "tall" else 52 * s

    # things that sit behind the body
    if shape == "cat":
        for sx in (-1, 1):
            d.polygon([(cx + sx * 40 * s, top + 30 * s), (cx + sx * 175 * s, top + 10 * s),
                       (cx + sx * 165 * s, top - 95 * s)], fill=body, outline=INK, width=lw)
            d.polygon([(cx + sx * 85 * s, top + 10 * s), (cx + sx * 150 * s, top + 5 * s),
                       (cx + sx * 148 * s, top - 55 * s)], fill=acc)
    if shape in ("blob", "robot"):
        d.line([(cx, top + 8 * s), (cx + 18 * s, top - 62 * s)], fill=INK, width=lw)
        d.ellipse([cx + 2 * s, top - 100 * s, cx + 46 * s, top - 56 * s],
                  fill=(255, 90, 90) if shape == "blob" else (255, 230, 80), outline=INK, width=lw // 2 + 2)
    for sx in (-1, 1):                          # feet
        d.ellipse([cx + sx * 85 * s - 55 * s, h - 78 * s, cx + sx * 85 * s + 55 * s, h - 12 * s],
                  fill=shade, outline=INK, width=lw)
    for sx in (-1, 1):                          # stubby arms
        ax = box[2] if sx == 1 else box[0]
        d.ellipse([ax - 28 * s + sx * 14 * s, fy + 50 * s, ax + 28 * s + sx * 14 * s, fy + 150 * s],
                  fill=body, outline=INK, width=lw)

    # body
    if shape == "robot":
        d.rounded_rectangle(box, radius=80 * s, fill=body, outline=INK, width=lw)
    else:
        d.ellipse(box, fill=body, outline=INK, width=lw)
    d.ellipse([box[0] + 60 * s, bot - 120 * s, box[2] - 60 * s, bot - 20 * s], fill=shade)   # belly shade
    d.ellipse([cx - 120 * s, top + 30 * s, cx - 40 * s, top + 70 * s], fill=tuple(min(255, c + 45) for c in body))

    # eyes
    def eye(ex, ey, r):
        if blink:
            d.arc([ex - r, ey - r // 3, ex + r, ey + r // 3 + 6 * s], 0, 180, fill=INK, width=lw // 2 + 2)
            return
        d.ellipse([ex - r, ey - r, ex + r, ey + r], fill=(255, 255, 255), outline=INK, width=lw // 2 + 2)
        pr = int(r * 0.52)
        d.ellipse([ex - pr + 4 * s, ey - pr + 4 * s, ex + pr + 4 * s, ey + pr + 4 * s], fill=INK)
        d.ellipse([ex + 2 * s, ey - pr + 2 * s, ex + 20 * s, ey - pr + 20 * s], fill=(255, 255, 255))

    if shape == "robot":
        d.rounded_rectangle([cx - 135 * s, fy - 50 * s, cx + 135 * s, fy + 50 * s], radius=40 * s,
                            fill=(30, 40, 60), outline=INK, width=lw // 2 + 2)
        for sx in (-1, 1):
            if blink:
                d.line([(cx + sx * eye_dx - 30 * s, fy), (cx + sx * eye_dx + 30 * s, fy)], fill=(120, 255, 255), width=lw)
            else:
                d.rounded_rectangle([cx + sx * eye_dx - 30 * s, fy - 28 * s, cx + sx * eye_dx + 30 * s, fy + 28 * s],
                                    radius=12 * s, fill=(120, 255, 255))
        for sx in (-1, 1):                      # headphones
            d.rounded_rectangle([cx + sx * 175 * s - 22 * s, fy - 40 * s, cx + sx * 175 * s + 22 * s, fy + 60 * s],
                                radius=14 * s, fill=(255, 120, 60), outline=INK, width=lw // 2 + 2)
        d.arc([cx - 175 * s, top - 40 * s, cx + 175 * s, top + 160 * s], 180, 360, fill=INK, width=lw)
    else:
        er = 40 * s if shape != "tall" else 34 * s
        eye(cx - eye_dx, fy, er)
        eye(cx + eye_dx, fy, er)
    if shape == "tall":                         # round glasses + eyebrows
        for sx in (-1, 1):
            d.ellipse([cx + sx * eye_dx - 50 * s, fy - 50 * s, cx + sx * eye_dx + 50 * s, fy + 50 * s],
                      outline=INK, width=lw // 2 + 3)
        d.line([(cx - 8 * s, fy), (cx + 8 * s, fy)], fill=INK, width=lw // 2)
        for sx in (-1, 1):
            d.line([(cx + sx * eye_dx - 28 * s, fy - 72 * s), (cx + sx * eye_dx + 28 * s, fy - 84 * s)],
                   fill=INK, width=lw)
    if shape in ("blob", "cat"):                # blush
        for sx in (-1, 1):
            d.ellipse([cx + sx * 135 * s - 28 * s, fy + 38 * s, cx + sx * 135 * s + 28 * s, fy + 76 * s],
                      fill=(255, 120, 130) if shape == "blob" else (255, 90, 140))
    if shape == "cat":                          # nose + whiskers
        d.polygon([(cx - 12 * s, fy + 28 * s), (cx + 12 * s, fy + 28 * s), (cx, fy + 44 * s)], fill=INK)
        for sx in (-1, 1):
            for k in (-1, 1):
                d.line([(cx + sx * 150 * s, fy + 52 * s), (cx + sx * 235 * s, fy + 52 * s + k * 18 * s)],
                       fill=INK, width=lw // 3 + 1)

    # mouth: 0 closed ... 3 wide open
    my = fy + 82 * s
    if mouth == 0:
        d.arc([cx - 42 * s, my - 30 * s, cx + 42 * s, my + 22 * s], 15, 165, fill=INK, width=lw // 2 + 2)
    else:
        mh = (16, 40, 66)[mouth - 1] * s
        mw = (46, 56, 66)[mouth - 1] * s
        d.ellipse([cx - mw, my - mh // 3, cx + mw, my - mh // 3 + mh], fill=(70, 20, 40), outline=INK, width=lw // 2 + 2)
        if mouth >= 2:
            d.ellipse([cx - mw // 2, my - mh // 3 + mh - 20 * s, cx + mw // 2, my - mh // 3 + mh + 2 * s],
                      fill=(255, 110, 130))
    if shape == "tall":                         # bow tie
        by = bot - 90 * s
        d.polygon([(cx, by), (cx - 70 * s, by - 34 * s), (cx - 70 * s, by + 34 * s)], fill=(235, 60, 70), outline=INK)
        d.polygon([(cx, by), (cx + 70 * s, by - 34 * s), (cx + 70 * s, by + 34 * s)], fill=(235, 60, 70), outline=INK)
        d.ellipse([cx - 16 * s, by - 16 * s, cx + 16 * s, by + 16 * s], fill=(255, 150, 150), outline=INK)
    return im.resize((SPR_W, SPR_H), Image.LANCZOS)


# ---------------------------------------------------------------- text helpers
def _wrap(draw, text, font, max_w):
    words, lines, cur = text.split(), [], []
    for wd in words:
        trial = " ".join(cur + [wd])
        if cur and draw.textlength(trial, font=font) > max_w:
            lines.append(cur)
            cur = [wd]
        else:
            cur.append(wd)
    if cur:
        lines.append(cur)
    return lines


def _is_key(word):
    core = "".join(ch for ch in word if ch.isalnum())
    return any(ch.isdigit() for ch in core) or (len(core) >= 3 and core.isupper())


def _draw_words(draw, lines, font, cx, y, line_h, base=(255, 255, 255), hi=(255, 224, 70), stroke=7):
    space = draw.textlength(" ", font=font)
    for ln in lines:
        widths = [draw.textlength(wd, font=font) for wd in ln]
        x = cx - (sum(widths) + space * (len(ln) - 1)) / 2
        for wd, wd_w in zip(ln, widths):
            draw.text((x, y), wd, font=font, fill=(hi if _is_key(wd) else base) + (255,),
                      stroke_width=stroke, stroke_fill=(15, 15, 25, 255))
            x += wd_w + space
        y += line_h


def _ease_out_back(x):
    x = max(0.0, min(1.0, x))
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def _star(cx, cy, r):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    return pts


def _base_layer():
    ys = np.arange(H, dtype=np.float32)[:, None]
    bottom = np.clip((ys - 650) / 800, 0, 1) * 150          # darken lower half so characters pop
    top = np.clip((380 - ys) / 380, 0, 1) * 120              # darken top so the hook is readable
    a = np.broadcast_to(np.maximum(bottom, top), (H, W)).astype(np.uint8)
    arr = np.zeros((H, W, 4), dtype=np.uint8)
    arr[..., 3] = a
    return Image.fromarray(arr, "RGBA")


def mouth_levels(pcm, n_frames, sr):
    """Loudness per video frame -> mouth opening 0..3."""
    hop = int(sr / FPS)
    amp = np.zeros(n_frames, dtype=np.float32)
    for i in range(n_frames):
        seg = pcm[i * hop:(i + 1) * hop + hop // 2]
        if len(seg):
            amp[i] = float(np.sqrt(np.mean(seg.astype(np.float32) ** 2)))
    ref = np.percentile(amp[amp > 0], 90) if np.any(amp > 0) else 1.0
    amp = np.clip(amp / max(ref, 1e-6), 0, 1.2)
    out = np.zeros(n_frames, dtype=np.int8)
    prev = 0.0
    for i, a in enumerate(amp):
        prev = max(a, prev * 0.55)                           # smooth so the mouth doesn't flicker
        out[i] = 0 if prev < 0.12 else 1 if prev < 0.38 else 2 if prev < 0.7 else 3
    return out, amp


# ---------------------------------------------------------------- renderer
def render(bg_path, voice_wav, pcm, sr, duration, timeline, chunks, cast_names, hook, category,
           end_text, out_path, log_path):
    """timeline: [{'slot':0/1,'start','end'}]  chunks: [{'slot','start','end','text'}]"""
    n = int(math.ceil(duration * FPS))
    mouths, amp = mouth_levels(pcm, n, sr)
    sprites = {name: {(m, b): make_sprite(CAST[name], m, b) for m in range(4) for b in (0, 1)} for name in cast_names}
    base = _base_layer()
    f_hook, f_cap, f_tag, f_chip = _font(88), _font(62), _font(34), _font(38)
    palette = [(255, 224, 70), (255, 120, 160), (110, 220, 255), (150, 255, 160), (255, 160, 80)]
    rng = random.Random(7)
    particles = []
    started = set()
    state = [{"scale": 0.9}, {"scale": 0.9}]
    slot_color = [CAST[cast_names[0]]["body"], CAST[cast_names[1]]["body"]]

    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(bg_path),
           "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", str(voice_wav),
           "-filter_complex", "[0:v][1:v]overlay=0:0:format=auto,format=yuv420p[v]",
           "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(out_path)]
    logf = open(log_path, "wb")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=logf)

    for i in range(n):
        t = i / FPS
        frame = base.copy()
        d = ImageDraw.Draw(frame)
        active = next((ln for ln in timeline if ln["start"] <= t < ln["end"]), None)

        # confetti when a line starts
        for k, ln in enumerate(timeline):
            if k not in started and t >= ln["start"]:
                started.add(k)
                for _ in range(7):
                    particles.append({"x": SLOT_X[ln["slot"]] + rng.uniform(-90, 90), "y": BASELINE - 430,
                                      "vx": rng.uniform(-150, 150), "vy": rng.uniform(-330, -140),
                                      "born": t, "c": rng.choice(palette), "r": rng.uniform(14, 26)})
        particles = [p for p in particles if t - p["born"] < 0.9]
        for p in particles:
            age = t - p["born"]
            px, py = p["x"] + p["vx"] * age, p["y"] + p["vy"] * age + 500 * age * age
            alpha = int(255 * (1 - age / 0.9))
            d.polygon(_star(px, py, p["r"]), fill=p["c"] + (alpha,))

        # characters
        for slot, name in enumerate(cast_names):
            speaking = active is not None and active["slot"] == slot
            st = state[slot]
            st["scale"] += ((1.07 if speaking else 0.95) - st["scale"]) * 0.25
            pop = _ease_out_back((t - 0.12 * slot) / 0.45)
            sc = st["scale"] * max(pop, 0.01)
            if speaking:
                lvl = int(mouths[i])
                bounce = -abs(math.sin(t * 10 + slot)) * (10 + 22 * min(1.0, float(amp[i])))
                tilt = math.sin(t * 6 + slot) * 3.5
            else:
                lvl = 0
                bounce = math.sin(t * 2 + slot) * 5
                tilt = math.sin(t * 1.5 + slot) * 1.2
            blink = 1 if ((t + slot * 1.3) % 3.4) < 0.13 else 0
            spr = sprites[name][(lvl, blink)]
            spr = spr.resize((max(1, int(SPR_W * sc)), max(1, int(SPR_H * sc))), Image.BILINEAR)
            spr = spr.rotate(tilt, resample=Image.BICUBIC, expand=True)
            x = int(max(0, min(W - spr.width, SLOT_X[slot] - spr.width // 2)))
            y = int(max(0, BASELINE + bounce - spr.height))
            frame.alpha_composite(spr, (x, y))

        # category chip (top-left, clear of Shorts' top-right buttons)
        cw = d.textlength(category.upper(), font=f_chip) + 44
        d.rounded_rectangle([50, 175, 50 + cw, 235], radius=30, fill=(255, 224, 70, 235))
        d.text((72, 183), category.upper(), font=f_chip, fill=INK + (255,))

        # hook (first 2.5 s) and end card (last 2.2 s)
        if t < 2.5:
            s = _ease_out_back(t / 0.3)
            fnt = _font(max(10, int(88 * min(1.0, 0.4 + 0.6 * s))))
            _draw_words(d, _wrap(d, hook.upper(), fnt, 900), fnt, W // 2, 300, 104, hi=(255, 224, 70), stroke=9)
        elif t > duration - 2.2:
            pulse = 1 + 0.05 * math.sin(t * 9)
            fnt = _font(int(70 * pulse))
            _draw_words(d, _wrap(d, end_text.upper(), fnt, 900), fnt, W // 2, 300, 86, hi=(255, 224, 70), stroke=8)

        # dialogue caption with the speaker's color
        ch = next((c for c in chunks if c["start"] <= t < c["end"]), None)
        if ch:
            slot = ch["slot"]
            col = slot_color[slot]
            lines = _wrap(d, ch["text"], f_cap, 820)[:3]
            line_h = 78
            box_h = line_h * len(lines) + 44
            pop_y = (1 - _ease_out_back((t - ch["start"]) / 0.14)) * 22
            y0 = 760 + pop_y
            d.rounded_rectangle([90, y0, W - 90, y0 + box_h], radius=44, fill=(14, 14, 26, 215), outline=col + (255,), width=8)
            tag = cast_names[slot].upper()
            tw = d.textlength(tag, font=f_tag) + 40
            d.rounded_rectangle([120, y0 - 26, 120 + tw, y0 + 26], radius=24, fill=col + (255,))
            d.text((140, y0 - 20), tag, font=f_tag, fill=INK + (255,))
            _draw_words(d, lines, f_cap, W // 2, y0 + 24, line_h)

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    rc = proc.wait()
    logf.close()
    if rc != 0:
        raise RuntimeError("Render failed: " + open(log_path, "rb").read()[-600:].decode("utf-8", "ignore"))
