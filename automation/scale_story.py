"""Voice first, then picture: speak a story with Chatterbox, derive every cue
from the real audio, render, mix. Usage: scale_story.py <story.json> <music> <out.mp4>"""
import json, subprocess, sys
import numpy as np, soundfile as sf, torch
from chatterbox.tts import ChatterboxTTS
story, music, out = json.load(open(sys.argv[1], encoding="utf-8")), sys.argv[2], sys.argv[3]
SR, FPS = 24000, 30
torch.manual_seed(7); model = ChatterboxTTS.from_pretrained(device="cpu")
def say(text):
    """Retry a take whose pace is implausible (skipped or invented words)."""
    best = None
    for _ in range(3):
        x = model.generate(text, exaggeration=0.5, cfg_weight=0.4).squeeze().numpy()
        loud = np.where(np.abs(x) > 0.01)[0]; x = x[max(0, loud[0] - 400): loud[-1] + 2400]
        wps = len(text.split()) / (len(x) / model.sr); off = abs(wps - 2.7)
        if best is None or off < best[0]: best = (off, x, wps)
        if 1.7 <= wps <= 3.9: break
    print(f"  {len(best[1])/model.sr:.2f}s {best[2]:.2f}wps {text}", flush=True)
    return slow(best[1] / np.abs(best[1]).max() * 0.85, best[2])
def slow(x, wps, target=2.9, floor=0.78):
    """Chatterbox reads at 3.5 to 4.4 wps; bring it to a calm pace, same pitch."""
    k = max(floor, min(1.0, target / wps))
    if k > 0.98: return x
    sf.write("s.wav", x, model.sr)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", "s.wav", "-af", f"atempo={k:.3f}", "s2.wav"], check=True)
    return sf.read("s2.wav")[0]
clips, caps, chapters, fx, t = [], [], [], [], 0.15
def line(text, gap):
    global t
    x = say(text); clips.append((t, x)); d = len(x) / model.sr
    caps.append({"from": round(t * FPS), "to": round((t + d + 0.15) * FPS), "text": text.replace("U Ks", "UKs").replace("U K", "UK")}); t += d + gap
for i, c in enumerate(story["chapters"]):
    start = 0 if i == 0 else t
    if i: t += 0.35; fx.append((start, "whoosh"))
    for l in c["lines"]: line(l, 0.3)
    if c.get("reveal"):
        t += 0.45; reveal = t; fx.append((reveal, "chime")); line(c["reveal"], 0.75)
    else: reveal = start + 9999          # teaser: one copy lands, the answer waits
    if c.get("map") and c.get("reveal"):
        n = len(json.load(open(f"remotion/src/scale/data/uk-{c['map']}.json"))["seeds"]); d0, d1 = 24 / FPS, reveal - start - 16 / FPS
        fx += [(start + d0 + (d1 - d0) * ((k / max(1, n - 1)) ** 1.6) + 14 / FPS, "pop") for k in range(n)]
    chapters.append({"from": round(start * FPS), "to": 0, "reveal": round(reveal * FPS), "title": c["title"], **{k: c[k] for k in ("map", "trip") if k in c}})
sub = t; line(story["outro"], 0.9)
for a, b in zip(chapters, chapters[1:]): a["to"] = b["from"]
frames = round(t * FPS); chapters[-1]["to"] = frames; dur = frames / FPS
subscribe = round((t - 3.2) * FPS)
json.dump({"kind": story["kind"], "frames": frames, "subscribeAt": subscribe, "chapters": chapters, "captions": caps}, open("props.json", "w"))
n = int(dur * SR) + 1; voice, eff = np.zeros(n), np.zeros(n)
def put(buf, at, x): i = int(at * SR); x = x[:max(0, n - i)]; buf[i:i + len(x)] += x
for at, x in clips: put(voice, at, np.interp(np.arange(0, len(x) / model.sr, 1 / SR), np.arange(len(x)) / model.sr, x))
def tone(f, d, a): q = np.arange(int(SR * d)) / SR; return a * np.sin(2 * np.pi * f * q) * np.exp(-q * 5 / d) * np.minimum(1, q * 400)
rng = np.random.default_rng(1)
for k, (at, kind) in enumerate(fx):
    if kind == "pop": put(eff, at, tone(330 * 2 ** ((k % 24) / 24), 0.08, 0.09))
    elif kind == "chime": [put(eff, at, tone(h, 0.8, 0.07)) for h in (523, 659, 784)]
    else:
        w = np.convolve(rng.standard_normal(int(SR * 0.4)), np.ones(12) / 12, "same"); put(eff, at, 0.12 * w * np.hanning(len(w)))
sf.write("voice.wav", voice, SR)
sf.write("mix.wav", np.clip(voice + eff, -1, 1), SR)
subprocess.run(["npx", "remotion", "render", "src/index.ts", "Story", "../silent.mp4", "--props=../props.json", "--log=error"], cwd="remotion", check=True)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", "silent.mp4", "-i", "mix.wav", "-stream_loop", "-1", "-i", music, "-filter_complex",
    f"[2:a]volume=0.09,afade=t=out:st={dur-1:.2f}:d=1[m];[1:a][m]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[a]",
    "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-t", f"{dur:.2f}", out], check=True)
print(f"DONE {out} {dur:.1f}s")
