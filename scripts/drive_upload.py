#!/usr/bin/env python3
"""Envia o MP4 gerado para uma pasta do Google Drive.

Espera:
  GOOGLE_TOKEN_JSON        token OAuth (refresh_token + client_id + client_secret)
  GOOGLE_DRIVE_FOLDER_ID   id da pasta de destino no Drive

Se faltar algo, sai silenciosamente (o artifact do run continua disponivel).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"


def access_token(info):
    for key in ("access_token", "token"):
        if info.get(key):
            return info[key]
    if not info.get("refresh_token"):
        raise SystemExit("token sem access_token/refresh_token")
    payload = {
        "client_id": info.get("client_id"),
        "client_secret": info.get("client_secret"),
        "refresh_token": info["refresh_token"],
        "grant_type": "refresh_token",
    }
    r = requests.post(TOKEN_URL, data=payload, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def upload(path, folder_id, token):
    boundary = "hokboundary"
    metadata = {"name": path.name, "parents": [folder_id]}
    body = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
        f"{json.dumps(metadata)}\r\n"
        f"--{boundary}\r\nContent-Type: video/mp4\r\n\r\n"
    ).encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    r = requests.post(
        UPLOAD_URL,
        params={"uploadType": "multipart", "fields": "id,name,webViewLink"},
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/related; boundary={boundary}",
        },
        data=body,
        timeout=120,
    )
    r.raise_for_status()
    return r.json()


def main():
    raw = os.environ.get("GOOGLE_TOKEN_JSON", "").strip()
    folder_id = os.environ.get("GOOGLE_DRIVE_FOLDER_ID", "").strip()
    if not raw:
        print("[drive] GOOGLE_TOKEN_JSON ausente; pulando")
        return 0
    if not folder_id:
        print("[drive] GOOGLE_DRIVE_FOLDER_ID ausente; pulando")
        return 0
    info = json.loads(raw)
    token = access_token(info)
    files = sorted(Path("out").glob("*.mp4"))
    if not files:
        print("[drive] nenhum mp4 em out/", file=sys.stderr)
        return 1
    for f in files:
        res = upload(f, folder_id, token)
        link = res.get("webViewLink") or f"https://drive.google.com/file/d/{res['id']}/view"
        print(f"[drive] enviado: {res.get('name')} -> {link}")
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
                fh.write(f"- Drive: [{res.get('name')}]({link})\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
