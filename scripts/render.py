#!/usr/bin/env python3
"""Renderiza um video 9:16 (1080x1920) a partir de roteiro + foto do produto.

Variaveis de ambiente (definidas pelo workflow):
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
import shutil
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

DEFAULT_SCRIPT = [
    "PARE de postar\nvideo sem IA",
    "Foto do produto,\nIA monta o video",
    "Publique e\nmarque como IA",
    "Vincule o produto.\nSalve este video",
    "\u2193 LINK NA\nDESCRICAO\nSegue para mais",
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


def read_scenes() -> list[str]:
    raw = os.environ.get("SCRIPT_INPUT", "").strip()
    lines = raw.splitlines() if raw else DEFAULT_SCRIPT
    return [ln.strip() for ln in lines if ln.strip()]


async def tts_line(text: str, voice: str, dest: Path) -> float:
    import edge_tts

    spoken = text.replace("\n", " ")
    last = None
    for attempt in range(3):
        try:
            await edge_tts.Communicate(spoken, voice).save(str(dest))
            if Path(dest).stat().st_size == 0:
                raise RuntimeError("mp3 vazio")
            break
        except Exception as exc:
            last = exc
            print(f"[tts] tentativa {attempt + 1} falhou: {exc}", file=sys.stderr)
            await asyncio.sleep(2 + attempt * 3)
    else:
        raise last if last else RuntimeError("tts falhou")
    dur = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(dest)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return max(1.0, float(dur))


def make_tone(dur: float, dest: Path) -> None:
    frames = int(SR * dur)
    buf = bytearray()
    per = max(1, int(SR / 5))
    for i in range(frames):
        t = i / SR
        syl = (i % per) / per
        env = 1.0 if syl < 0.8 else (1.0 - (syl - 0.8) / 0.2)
        val = int(0.5 * math.sin(2 * math.pi * 170 * t) * env * 26000)
        buf += struct.pack("<h", val)
    with wave.open(str(dest), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(bytes(buf))


async def narrate(scenes, voice, work):
    files, durs = [], []
    for idx, text in enumerate(scenes):
        mp3 = work / f"line{idx}.mp3"
        wav = work / f"line{idx}.wav"
        try:
            d = await tts_line(text, voice, mp3)
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3),
                 "-ar", str(SR), "-ac", "1", str(wav)],
                check=True,
            )
            print(f"[tts] {idx}: {d:.2f}s {text.replace(chr(10), ' / ')}")
        except Exception as exc:
            print(f"[tts] falhou ({exc}); usando tom de teste", file=sys.stderr)
            d = 2.5
            wav = work / f"line{idx}_tone.wav"
            make_tone(d, wav)
        files.append(wav)
        durs.append(d)
    return files, durs


def concat_audio(files, dest):
    lst = Path(dest).with_suffix(".txt").resolve()
    lst.write_text("".join(f"file '{Path(f).resolve()}'
" for f in files), encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", str(lst), "-ar", str(SR), "-ac", "1", "-af", "apad=pad_dur=0.25",
         "-ac", "2", str(Path(dest).resolve())],
        check=True,
    )


def visual_input(photo):
    if photo and photo.exists():
        return ["-loop", "1", "-i", str(photo)]
    return ["-f", "lavfi", "-i", f"color=c=0x0d0d12:s={W}x{H}:r={FPS}"]


MAX_WIDTH_RATIO = 0.90
FONTSIZE = 78


def check_width(text, fontfile):
    """Avisa se alguma linha ultrapassa 90% da largura (margem + contorno)."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return
    font = ImageFont.truetype(fontfile, FONTSIZE)
    draw = ImageDraw.Draw(Image.new("RGB", (4, 4)))
    for line in text.split("\n"):
        if not line:
            continue
        width = draw.textbbox((0, 0), line, font=font)[2] + 2 * 7
        pct = width / W * 100
        tag = "OK" if width <= MAX_WIDTH_RATIO * W else "LARGO"
        print(f"[largura] {pct:5.1f}% {tag}  {line!r}")
        if tag == "LARGO":
            print(f"[largura] AVISO: {line!r} passa de 90%", file=sys.stderr)


def build_ffmpeg(scenes, durs, audio, photo, dest):
    total = sum(durs) + 0.25 * len(durs)
    fontfile = font()
    has_photo = bool(photo and photo.exists())
    parts = []
    if has_photo:
        parts.append(
            f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},boxblur=20:1,eq=brightness=-0.35:saturation=0.8[v0]"
        )
        prev = "v0"
    else:
        prev = "0:v"
    t = 0.0
    for idx, (text, d) in enumerate(zip(scenes, durs)):
        d += 0.25
        txt = audio.parent / f"scene{idx}.txt"
        txt.write_text(text, encoding="utf-8")
        nxt = f"s{idx}"
        parts.append(
            f"[{prev}]drawtext=fontfile={fontfile}:textfile={txt}:"
            f"fontsize=78:fontcolor=white:line_spacing=26:"
            f"borderw=7:bordercolor=black:x=(w-text_w)/2:y=(h-text_h)/2:"
            f"enable='between(t,{t:.2f},{t + d:.2f})'[{nxt}]"
        )
        prev = nxt
        t += d
    parts.append(f"[{prev}]format=yuv420p[vout]")
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        *visual_input(photo),
        "-i", str(audio),
        "-filter_complex", ";".join(parts),
        "-map", "[vout]", "-map", "1:a",
        "-t", f"{total:.2f}",
        "-r", str(FPS),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k", "-ar", str(SR), "-ac", "2",
        "-shortest", "-movflags", "+faststart",
        str(dest),
    ]
    subprocess.run(cmd, check=True)


async def main():
    name = os.environ.get("PRODUCT_NAME", "produto-teste")
    voice = os.environ.get("VOICE", "pt-BR-FranciscaNeural")
    out = Path("out")
    work = Path(".work")
    out.mkdir(exist_ok=True)
    work.mkdir(exist_ok=True)
    scenes = read_scenes()
    print(f"[render] {len(scenes)} cenas | voz={voice}")
    files, durs = await narrate(scenes, voice, work)
    audio = work / "full.wav"
    concat_audio(files, audio)
    photo = Path("assets/product.jpg")
    dest = out / f"{slug(name)}.mp4"
    build_ffmpeg(scenes, durs, audio, photo if photo.exists() else None, dest)
    print(f"[render] ok -> {dest} ({dest.stat().st_size // 1024} KB)")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(f"- \`{dest}\` ({dest.stat().st_size // 1024} KB)\n")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
