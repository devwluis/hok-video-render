#!/usr/bin/env python3
"""Baixa a imagem principal do produto a partir da URL (Shopee/Mercado Livre).

Estrategia: JSON-LD (Product.image) > Open Graph (og:image) > Twitter card.
Salva em assets/product.jpg. Falha silenciosamente (render segue sem foto).
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import requests

UA = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Mobile Safari/537.36")
MAX_BYTES = 8 * 1024 * 1024


def pick_url(html):
    for block in re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html, re.S | re.I,
    ):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            img = item.get("image")
            if isinstance(img, str):
                return img
            if isinstance(img, list) and img:
                first = img[0]
                return first if isinstance(first, str) else first.get("url")
            if isinstance(img, dict):
                return img.get("url")
    for pat in (
        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image',
        r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)',
    ):
        m = re.search(pat, html, re.I)
        if m:
            return m.group(1)
    return None


def fetch(url, dest):
    headers = {"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9"}
    r = requests.get(url, headers=headers, timeout=40)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    if "image" not in ctype:
        print(f"[img] content-type inesperado: {ctype}", file=sys.stderr)
        return False
    if len(r.content) > MAX_BYTES:
        print("[img] imagem grande demais", file=sys.stderr)
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    print(f"[img] salvo {dest} ({len(r.content) // 1024} KB)")
    return True


def main():
    url = os.environ.get("PRODUCT_URL", "").strip()
    if not url:
        print("[img] PRODUCT_URL vazio; seguindo sem foto")
        return 0
    headers = {"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9"}
    try:
        page = requests.get(url, headers=headers, timeout=40)
        page.raise_for_status()
    except Exception as exc:
        print(f"[img] falha ao abrir pagina: {exc}", file=sys.stderr)
        return 0
    img_url = pick_url(page.text)
    if not img_url:
        print("[img] nenhuma imagem encontrada", file=sys.stderr)
        return 0
    try:
        fetch(img_url, Path("assets/product.jpg"))
    except Exception as exc:
        print(f"[img] falha no download: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
