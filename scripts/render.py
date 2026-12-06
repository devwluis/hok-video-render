#!/usr/bin/env python3
"""Renderiza um video 9:16 (1080x1920) para Shopee Video.

Cada cena tem uma DURACAO FIXA (timeline). O audio de cada cena e gerado pelo
Edge TTS e em seguida ajustado (ffmpeg atempo) para caber exatamente na janela
da cena. Se o TTS falhar, o tom de teste tambem e cortado/preenchido na janela,
garantindo que narracao e blocos fiquem sincronizados nos 15s.

Env:
  PRODUCT_NAME  nome do produto
  PRODUCT_URL   URL do produto (opcional)
  SCRIPT_INPUT  roteiro; uma cena por linha
  VOICE         voz Edge TTS (default pt-BR-FranciscaNeural)

Saida: out/<slug>.mp4
"""
from __future__ import annotations

import asyncio
import math
import os
import re
import struct
import subprocess
import sys
import wave
from pathlib import Path

W, H, FPS = 1080, 1920, 30
SR = 48000
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
MAX_WIDTH_RATIO = 0.90
FONTSIZE = 78

# (texto da cena, duracao fixa em segundos) -> 15,0s
DEFAULT_SCENES = [
    ("PARE de postar\nvídeo sem IA", 2.5),
    ("Foto do produto,\nIA monta o vídeo", 2.5),
    ("Publique e\nmarque como IA", 3.0),
    ("Vincule o produto.\nSalve este vídeo", 4.0),
    ("\u2193 LINK NA\nDESCRIÇÃO\nSegue para mais", 3.0),
]


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "produto"


def font() -> str:
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            return f
    try:
        found = subprocess.run(
            ["fc-match", "-f", "%{file}", "dejavu sans:bold"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        if found:
            return found
    except Exception:
        pass
    return FONT_CANDIDATES[0]


def read_scenes():
    """Le SCRIPT_INPUT e distribui 15s proporcionalmente ao texto."""
    raw = os.environ.get("SCRIPT_INPUT", "").strip()
    if not raw:
        return list(DEFAULT_SCENES)
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    total_chars = sum(len(ln) for ln in lines) or 1
    scenes = []
    for ln in lines:
        dur = max(1.5, round(15.0 * len(ln) / total_chars, 2))
        scenes.append((ln, dur))
    return scenes


def check_width(text: str, fontfile: str) -> None:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return
    f = ImageFont.truetype(fontfile, FONTSIZE)
    draw = ImageDraw.Draw(Image.new("RGB", (4, 4)))
    for line in text.split("\n"):
        if not line:
            continue
        width = draw.textbbox((0, 0), line, font=f)[2] + 2 * 7
        pct = width / W * 100
        tag = "OK" if width <= MAX_WIDTH_RATIO * W else "LARGO"
        print(f"[largura] {pct:5.1f}% {tag}  {line!r}")
        if tag == "LARGO":
            print(f"[largura] AVISO: {line!r} passa de 90%", file=sys.stderr)


def probe_dur(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)


async def tts_line(text: str, voice: str, dest: Path) -> None:
    import edge_tts

    spoken = text.replace("\n", " ")
    last = None
    for attempt in range(3):
        try:
            await edge_tts.Communicate(spoken, voice).save(str(dest))
            if Path(dest).stat().st_size == 0:
                raise RuntimeError("mp3 vazio")
            print(f"[tts] ok tentativa {attempt + 1}: {spoken!r}")
            return
        except Exception as exc:
            last = exc
            print(f"[tts] tentativa {attempt + 1} falhou: {exc}", file=sys.stderr)
            await asyncio.sleep(2 + attempt * 3)
    raise last if last else RuntimeError("tts falhou")


def make_tone(dur: float, dest: Path) -> None:
    frames = int(SR * dur)
    buf = bytearray()
    per = max(1, int(SR / 5))
    for i in range(frames):
        t = i / SR
        syl = (i % per) / per
        env = 1.0 if syl < 0.8 else (1.0 - (syl - 0.8) / 0.2)
        buf += struct.pack("<h", int(0.5 * math.sin(2 * math.pi * 170 * t) * env * 26000))
    with wave.open(str(dest), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(bytes(buf))


def fit_to_window(src_wav: Path, window: float, dest: Path) -> float:
    """Ajusta o audio para caber exatamente na janela da cena (atempo)."""
    dur = probe_dur(src_wav)
    tempo = max(0.5, min(2.0, dur / window))
    af = f"atempo={tempo:.4f},apad=whole_dur={window:.3f},atrim=0:{window:.3f}"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src_wav),
         "-af", af, "-ar", str(SR), "-ac", "1", str(dest)],
        check=True,
    )
    print(f"[fit] {src_wav.name}: {dur:.2f}s -> janela {window:.2f}s (tempo {tempo:.3f})")
    return window


async def narrate(scenes, voice, work):
    clips = []
    for idx, (text, window) in enumerate(scenes):
        mp3 = work / f"line{idx}.mp3"
        raw = work / f"line{idx}_raw.wav"
        fitted = work / f"line{idx}_fit.wav"
        try:
            await tts_line(text, voice, mp3)
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3),
                 "-ar", str(SR), "-ac", "1", str(raw)],
                check=True,
            )
            print(f"[tts] {idx}: {text.splitlines()[0]!r} mp3={probe_dur(mp3):.2f}s")
        except Exception as exc:
            print(f"[tts] FALLBACK tom na cena {idx}: {exc}", file=sys.stderr)
            make_tone(window, raw)
        fit_to_window(raw, window, fitted)
        clips.append(fitted)
    return clips


def concat_audio(files, dest):
    lst = Path(dest).with_suffix(".txt").resolve()
    lst.write_text("".join(f"file '{Path(f).resolve()}'\n" for f in files), encoding="utf-8")
    print(f"[concat] {len(files)} clips -> {dest}")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", str(lst), "-ar", str(SR), "-ac", "2", str(Path(dest).resolve())],
        check=True,
    )


def visual_input(photo):
    if photo and photo.exists():
        return ["-loop", "1", "-i", str(photo)]
    return ["-f", "lavfi", "-i", f"color=c=0x0d0d12:s={W}x{H}:r={FPS}"]


def build_ffmpeg(scenes, audio: Path, photo, dest):
    total = sum(d for _, d in scenes)
    fontfile = font()
    parts = []
    if photo and photo.exists():
        parts.append(
            f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},boxblur=20:1,eq=brightness=-0.35:saturation=0.8[v0]"
        )
        prev = "v0"
    else:
        prev = "0:v"

    t = 0.0
    for idx, (text, d) in enumerate(scenes):
        check_width(text, fontfile)
        txt = audio.parent / f"scene{idx}.txt"
        txt.write_text(text, encoding="utf-8")
        nxt = f"s{idx}"
        parts.append(
            f"[{prev}]drawtext=fontfile={fontfile}:textfile={txt}:"
            f"fontsize={FONTSIZE}:fontcolor=white:line_spacing=26:"
            f"borderw=7:bordercolor=black:x=(w-text_w)/2:y=(h-text_h)/2:"
            f"enable='between(t,{t:.2f},{t + d:.2f})'[{nxt}]"
        )
        prev = nxt
        t += d
    parts.append(f"[{prev}]format=yuv420p[vout]")

    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        *visual_input(photo), "-i", str(audio),
        "-filter_complex", ";".join(parts),
        "-map", "[vout]", "-map", "1:a",
        "-t", f"{total:.2f}", "-r", str(FPS),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k", "-ar", str(SR), "-ac", "2",
        "-shortest", "-movflags", "+faststart",
        str(dest),
    ]
    print("[ffmpeg] " + " ".join(cmd))
    subprocess.run(cmd, check=True)


async def main():
    name = os.environ.get("PRODUCT_NAME", "produto-teste")
    voice = os.environ.get("VOICE", "pt-BR-FranciscaNeural")
    out = Path("out")
    work = Path(".work")
    out.mkdir(exist_ok=True)
    work.mkdir(exist_ok=True)

    scenes = read_scenes()
    total = sum(d for _, d in scenes)
    print(f"[render] {len(scenes)} cenas | janela {total:.2f}s | voz={voice}")
    for i, (txt, d) in enumerate(scenes):
        print(f"[cena] {i}: {d:.2f}s {txt.splitlines()[0]!r}")

    clips = await narrate(scenes, voice, work)
    audio = work / "full.wav"
    concat_audio(clips, audio)
    adur = probe_dur(audio)
    print(f"[audio] duracao final: {adur:.2f}s (esperado {total:.2f}s)")
    if abs(adur - total) > 0.15:
        print(f"[audio] AVISO: diferenca de {adur - total:+.2f}s", file=sys.stderr)

    photo = Path("assets/product.jpg")
    dest = out / f"{slug(name)}.mp4"
    build_ffmpeg(scenes, audio, photo if photo.exists() else None, dest)
    final = probe_dur(dest)
    print(f"[render] ok -> {dest} ({dest.stat().st_size // 1024} KB, {final:.2f}s)")

    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(f"- `{dest}` ({dest.stat().st_size // 1024} KB, {final:.2f}s)\n")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
