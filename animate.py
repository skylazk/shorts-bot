"""Original cartoon cast + frame renderer. Everything is drawn in code, so there are no third-party art licenses.
Hosts talk (mouth follows the audio loudness), nod, blink, and a name plate lights up for whoever is speaking."""
import math, random, subprocess, textwrap
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SPR_W, SPR_H = 480, 560
BASELINE = 1565                    # bottom of the avatars; the desk (top at y=1500) hides the cut-off
DESK_TOP = 1500
SLOT_X = (290, 790)                # left / right character centers
INK = (30, 30, 45)

# Four original "podcast host" avatars (flat illustration style, drawn in code: no third-party art licenses).
# Two of them (one male, one female voice) host each video.
CAST = {
    "Kai": dict(look="beanie", skin=(198, 134, 92), hair=(30, 25, 25), top=(255, 138, 64), color=(255, 138, 64),
                voice="en-US-BrianMultilingualNeural", fallback="en-US-GuyNeural", rate="+4%",
                persona="laid-back and funny, a bit of a skeptic who says 'wait, seriously?' before he is convinced"),
    "Maya": dict(look="bun", skin=(255, 219, 186), hair=(120, 60, 40), top=(160, 105, 250), color=(190, 140, 255),
                 voice="en-US-AvaMultilingualNeural", fallback="en-US-JennyNeural", rate="+4%",
                 persona="the enthusiastic one who actually looked it up and gets excited explaining it"),
    "Dev": dict(look="curly", skin=(141, 85, 56), hair=(25, 20, 20), top=(36, 190, 178), color=(40, 205, 190),
                voice="en-US-AndrewMultilingualNeural", fallback="en-US-AndrewNeural", rate="+3%",
                persona="dry-humored, great at comparisons, lightly roasts the facts"),
    "Rin": dict(look="bob", skin=(240, 190, 140), hair=(28, 28, 58), top=(255, 92, 112), color=(255, 105, 125),
                voice="en-US-EmmaMultilingualNeural", fallback="en-US-AriaNeural", rate="+5%",
                persona="quick-witted and curious, asks the sharp follow-up questions"),
}
MALE, FEMALE = ["Kai", "Dev"], ["Maya", "Rin"]


def _font(size):
    try:
        return ImageFont.truetype(FONT, size)
    except OSError:
        return ImageFont.load_default()


def _dk(c, f):
    return tuple(int(v * f) for v in c)


# ---------------------------------------------------------------- sprites
def make_sprite(spec, mouth, blink, ss=2):
    """Head-and-shoulders avatar. mouth 0..3 (closed..wide open), blink 0/1."""
    s = ss
    S = lambda v: int(v * s)
    w, h = SPR_W * s, SPR_H * s
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = w // 2
    skin, hair, top, look = spec["skin"], spec["hair"], spec["top"], spec["look"]
    skin_sh, top_sh, brow_c = _dk(skin, 0.86), _dk(top, 0.78), _dk(hair, 0.8)
    lw = S(5)

    # hair that sits behind the head
    if look == "bun":
        d.ellipse([cx - S(130), S(95), cx + S(130), S(335)], fill=hair)
    if look == "bob":
        d.rounded_rectangle([cx - S(140), S(98), cx + S(140), S(372)], radius=S(72), fill=hair)

    # neck and shoulders
    d.rectangle([cx - S(36), S(320), cx + S(36), S(440)], fill=skin_sh)
    d.rounded_rectangle([cx - S(215), S(402), cx + S(215), S(760)], radius=S(120), fill=top, outline=INK, width=lw)
    if look == "beanie":                                    # hoodie: hood ring + strings
        d.ellipse([cx - S(98), S(380), cx + S(98), S(480)], fill=top_sh, outline=INK, width=lw)
        d.ellipse([cx - S(62), S(394), cx + S(62), S(458)], fill=skin_sh)
        for sx in (-1, 1):
            d.line([(cx + sx * S(26), S(446)), (cx + sx * S(30), S(526))], fill=(240, 240, 240), width=S(5))
    elif look == "bun":                                     # jacket over a white tee + headphones around the neck
        d.polygon([(cx - S(55), S(402)), (cx + S(55), S(402)), (cx, S(500))], fill=(245, 245, 250), outline=INK)
        d.arc([cx - S(104), S(330), cx + S(104), S(490)], 0, 180, fill=(40, 40, 58), width=S(12))
        for sx in (-1, 1):
            d.rounded_rectangle([cx + sx * S(104) - S(17), S(392), cx + sx * S(104) + S(17), S(452)], radius=S(9),
                                fill=(40, 40, 58), outline=INK, width=S(3))
    elif look == "curly":                                   # crew-neck tee
        d.ellipse([cx - S(66), S(386), cx + S(66), S(462)], fill=skin_sh, outline=top_sh, width=S(9))
    else:                                                   # bomber jacket with zipper and collar
        d.polygon([(cx - S(60), S(402)), (cx, S(470)), (cx + S(60), S(402))], fill=skin_sh)
        d.line([(cx, S(470)), (cx, S(560))], fill=(250, 250, 250), width=S(5))
        for sx in (-1, 1):
            d.polygon([(cx + sx * S(60), S(402)), (cx + sx * S(14), S(470)), (cx + sx * S(96), S(440))],
                      fill=_dk(top, 0.88), outline=INK)

    # ears, head
    for sx in (-1, 1):
        d.ellipse([cx + sx * S(116) - S(22), S(228), cx + sx * S(116) + S(22), S(274)], fill=skin_sh, outline=INK, width=S(4))
    d.ellipse([cx - S(116), S(108), cx + S(116), S(362)], fill=skin, outline=INK, width=lw)
    if look == "bob":
        for sx in (-1, 1):
            d.ellipse([cx + sx * S(116) - S(8), S(264), cx + sx * S(116) + S(8), S(280)], fill=(245, 200, 70))

    # face
    ey, edx = S(240), S(46)
    for sx in (-1, 1):
        ex = cx + sx * edx
        if blink:
            d.line([(ex - S(14), ey), (ex + S(14), ey)], fill=INK, width=S(5))
        else:
            d.ellipse([ex - S(14), ey - S(17), ex + S(14), ey + S(17)], fill=(255, 255, 255), outline=INK, width=S(3))
            d.ellipse([ex - S(7), ey - S(9), ex + S(8), ey + S(10)], fill=INK)
            d.ellipse([ex + S(1), ey - S(7), ex + S(5), ey - S(3)], fill=(255, 255, 255))
        d.line([(ex - sx * S(18), ey - S(30) + (S(4) if sx == -1 else 0)), (ex + sx * S(18), ey - S(33) - (S(0) if sx == -1 else S(3)))],
               fill=brow_c, width=S(7))
        if look == "bob":                                   # lashes
            d.line([(ex + sx * S(10), ey - S(10)), (ex + sx * S(22), ey - S(18))], fill=INK, width=S(4))
    d.arc([cx - S(14), S(262), cx + S(14), S(292)], 20, 160, fill=_dk(skin, 0.7), width=S(4))
    my = S(314)
    if mouth == 0:
        d.arc([cx - S(30), my - S(14), cx + S(30), my + S(22)], 20, 160, fill=INK, width=S(5))
    else:
        mw, mh = (22, 26, 30)[mouth - 1], (10, 24, 40)[mouth - 1]
        d.ellipse([cx - S(mw), my, cx + S(mw), my + S(mh)], fill=(85, 28, 45), outline=INK, width=S(3))
        if mouth >= 2:
            d.rectangle([cx - S(mw) + S(7), my + S(2), cx + S(mw) - S(7), my + S(9)], fill=(250, 250, 250))
        if mouth >= 3:
            d.ellipse([cx - S(14), my + S(mh) - S(16), cx + S(14), my + S(mh) - S(2)], fill=(235, 100, 120))

    # front hair and accessories
    if look == "beanie":
        d.chord([cx - S(128), S(58), cx + S(128), S(330)], 180, 360, fill=(40, 44, 62), outline=INK, width=lw)
        d.rounded_rectangle([cx - S(131), S(168), cx + S(131), S(210)], radius=S(18), fill=(62, 68, 92), outline=INK, width=lw)
        for sx in (-1, 1):
            d.rectangle([cx + sx * S(112) - S(7), S(212), cx + sx * S(112) + S(7), S(252)], fill=hair)
    elif look == "bun":
        d.ellipse([cx - S(44), S(40), cx + S(44), S(124)], fill=hair, outline=INK, width=S(4))
        d.chord([cx - S(122), S(96), cx + S(122), S(300)], 180, 360, fill=hair)
        d.polygon([(cx - S(122), S(198)), (cx + S(6), S(146)), (cx + S(122), S(200)), (cx + S(122), S(160)),
                   (cx - S(122), S(160))], fill=hair)
    elif look == "curly":
        for i in range(11):
            ang = math.radians(188 + i * 16.4)
            px, py = cx + S(102) * math.cos(ang), S(215) + S(104) * math.sin(ang)
            d.ellipse([px - S(38), py - S(38), px + S(38), py + S(38)], fill=hair)
        for dx in (-45, 0, 45):
            d.ellipse([cx + S(dx) - S(40), S(98), cx + S(dx) + S(40), S(178)], fill=hair)
        for sx in (-1, 1):                                   # round glasses
            ex = cx + sx * edx
            d.rounded_rectangle([ex - S(27), ey - S(23), ex + S(27), ey + S(23)], radius=S(12), outline=(30, 30, 45), width=S(5))
        d.line([(cx - edx + S(27), ey - S(4)), (cx + edx - S(27), ey - S(4))], fill=(30, 30, 45), width=S(5))
    else:
        d.rounded_rectangle([cx - S(124), S(100), cx + S(124), S(188)], radius=S(44), fill=hair)
        for sx in (-1, 1):
            d.rounded_rectangle([cx + sx * S(120) - S(20), S(150), cx + sx * S(120) + S(20), S(368)], radius=S(20), fill=hair)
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


def _desk_layer():
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([24, DESK_TOP, W - 24, DESK_TOP + 150], radius=34, fill=(22, 24, 44, 245))
    d.rounded_rectangle([24, DESK_TOP, W - 24, DESK_TOP + 10], radius=5, fill=(255, 255, 255, 70))
    return im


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
           end_text, out_path, log_path, end_start=None):
    """timeline: [{'slot':0/1,'start','end'}]  chunks: [{'slot','start','end','text'}]"""
    end_start = duration - 2.2 if end_start is None else end_start
    n = int(math.ceil(duration * FPS))
    mouths, amp = mouth_levels(pcm, n, sr)
    sprites = {name: {(m, b): make_sprite(CAST[name], m, b) for m in range(4) for b in (0, 1)} for name in cast_names}
    base = _base_layer()
    f_hook, f_cap, f_tag, f_chip = _font(88), _font(62), _font(34), _font(38)
    state = [{"scale": 0.9}, {"scale": 0.9}]
    slot_color = [CAST[cast_names[0]]["color"], CAST[cast_names[1]]["color"]]
    desk = _desk_layer()
    f_name = _font(40)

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

        # characters
        for slot, name in enumerate(cast_names):
            speaking = active is not None and active["slot"] == slot
            st = state[slot]
            st["scale"] += ((1.04 if speaking else 0.97) - st["scale"]) * 0.25
            pop = _ease_out_back((t - 0.12 * slot) / 0.45)
            sc = st["scale"] * max(pop, 0.01)
            if speaking:
                lvl = int(mouths[i])
                bounce = -abs(math.sin(t * 9 + slot)) * (4 + 12 * min(1.0, float(amp[i])))
                tilt = math.sin(t * 5 + slot) * 2.2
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

        # studio desk in front of the hosts, with name plates that light up for the speaker
        frame.alpha_composite(desk)
        for slot, name in enumerate(cast_names):
            on = active is not None and active["slot"] == slot
            col = slot_color[slot]
            tw = d.textlength(name.upper(), font=f_name) + 56
            x0 = SLOT_X[slot] - tw / 2
            d.rounded_rectangle([x0, DESK_TOP + 28, x0 + tw, DESK_TOP + 86], radius=18,
                                fill=(col + (255,)) if on else (52, 55, 78, 255))
            d.text((x0 + 28, DESK_TOP + 36), name.upper(), font=f_name, fill=(INK if on else (170, 175, 200)) + (255,))

        # category chip (top-left, clear of Shorts' top-right buttons)
        cw = d.textlength(category.upper(), font=f_chip) + 44
        d.rounded_rectangle([50, 175, 50 + cw, 235], radius=30, fill=(255, 224, 70, 235))
        d.text((72, 183), category.upper(), font=f_chip, fill=INK + (255,))

        # hook (first 2.5 s) and end card (last 2.2 s)
        if t < 2.5:
            s = _ease_out_back(t / 0.3)
            fnt = _font(max(10, int(88 * min(1.0, 0.4 + 0.6 * s))))
            _draw_words(d, _wrap(d, hook.upper(), fnt, 900), fnt, W // 2, 300, 104, hi=(255, 224, 70), stroke=9)
        elif t >= end_start:
            pulse = 1 + 0.05 * math.sin(t * 9)
            fnt = _font(int(66 * pulse))
            _draw_words(d, _wrap(d, end_text.upper(), fnt, 900), fnt, W // 2, 300, 82, hi=(255, 224, 70), stroke=8)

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
