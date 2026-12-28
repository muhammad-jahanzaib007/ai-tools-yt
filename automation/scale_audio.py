"""Soundtrack for a scale video: timed lines (kokoro|chatterbox|none) + pops + music.
Usage: scale_audio.py <TrueSize|LightRace> <engine> <silent.mp4> <music> <out.mp4>"""
import subprocess, sys
import numpy as np, soundfile as sf
comp, engine, video, music, out = sys.argv[1:]
SR, DUR = 24000, 15.5
LINES = {"TrueSize": [(0.15, "How many U Ks fit inside Australia?"), (3.1, "Take a guess, before it fills up."),
                      (10.1, "Almost thirty two!"), (12.3, "Subscribe for more like this.")],
         "LightRace": [(0.15, "This is the speed of light."), (2.4, "In real time, from Earth to the Moon."),
                       (6.2, "Nothing in the universe is faster."), (9.2, "And Mars? About three minutes, at its closest."),
                       (12.9, "Subscribe for more like this.")]}[comp]
if engine == "kokoro":
    from kokoro_onnx import Kokoro
    k = Kokoro("kokoro-v1.0.onnx", "voices-v1.0.bin")
    say = lambda t: k.create(t, voice="bf_emma", speed=1.0, lang="en-gb")
elif engine == "chatterbox":
    import torch
    from chatterbox.tts import ChatterboxTTS
    torch.manual_seed(7); m = ChatterboxTTS.from_pretrained(device="cpu")
    say = lambda t: (m.generate(t, exaggeration=0.55, cfg_weight=0.4).squeeze().numpy(), m.sr)
else:
    say = None
n = int(SR * DUR); voice = np.zeros(n); fx = np.zeros(n); free = 0.0
def put(buf, t, x):
    i = int(t * SR); x = x[: n - i]; buf[i:i + len(x)] += x
for t, line in LINES if say else []:
    x, sr = say(line); x = np.interp(np.arange(0, len(x) / sr, 1 / SR), np.arange(len(x)) / sr, x)
    loud = np.where(np.abs(x) > 0.01)[0]; x = x[max(0, loud[0] - 400): loud[-1] + 2000]
    t = max(t, free); print(f"{t:.2f}s +{len(x)/SR:.2f}s {line}"); put(voice, t, x / np.abs(x).max() * 0.85); free = t + len(x) / SR + 0.12
def tone(f, d, a): q = np.arange(int(SR * d)) / SR; return a * np.sin(2 * np.pi * f * q * (1 + 0.6 * np.exp(-q * 60))) * np.exp(-q * 5 / d)
if comp == "TrueSize":
    for i in range(32): put(fx, (48 + 237 * (i / 31) ** 2 + 14) / 30, tone(330 * 2 ** (i / 24), 0.09, 0.22))
    for h in (523, 659, 784): put(fx, 299 / 30, tone(h, 0.7, 0.14))
else:
    hop = round((384400 - 6371 - 1737.4) / 299792.458 * 30)
    for i in range(1, 12): put(fx, (60 + hop * i) / 30, tone(880 if i % 2 else 587, 0.25, 0.2))
put(fx, (368 + 33) / 30, tone(1200, 0.05, 0.25))
sf.write("mix.wav", np.clip(voice + fx * (0.6 if say else 1.3), -1, 1), SR)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video, "-i", "mix.wav", "-stream_loop", "-1", "-i", music, "-filter_complex",
  f"[2:a]volume={0.10 if say else 0.3},afade=t=out:st=14.8:d=0.7[m];[1:a][m]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[a]",
  "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-t", str(DUR), out], check=True)
