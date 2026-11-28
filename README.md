# news-to-video-pipeline

Published as a portfolio reference. All rights reserved: you may read the code, but not reuse or redistribute it.

A daily routine that turns one piece of tech news into a short vertical video,
asks a human for approval on Telegram, and publishes it to TikTok, Instagram
and Facebook.

It runs unattended in a single Docker container. Nothing is published without
passing automated checks, and the owner can approve, veto or swap the story
from her phone.

## What it does

- Reads a closed list of official and trade-press RSS feeds.
- Asks an Anthropic model to pick one story and write a six-scene script in
  Brazilian Portuguese.
- Runs deterministic checks (length, numbers, copied text, brand name, banned
  terms) and a per-field fidelity judge against the source article.
- Renders a 1080x1920, 30 fps video from HTML templates with headless Chrome
  and ffmpeg, with ElevenLabs narration over a music bed.
- Sends the preview to Telegram with three buttons: Approve, Swap story, Veto.
  A plain text reply is an edit request and triggers a re-render.
- Uploads the video to Cloudflare R2 and publishes through the Buffer API.
- On Saturdays it turns a blog article into a video. On Sundays it writes a
  weekly roundup, posted to WordPress as an article and published as a video.

## Daily flow

All times are America/Sao_Paulo.

| Time  | Step |
|-------|------|
| 07:30 | Preparation starts: story, script, checks, video, audio |
| 08:00 | Preview arrives on Telegram |
| 12:00 | Publication (silence counts as approval, except for sensitive stories) |
| 13:00 | Cut-off: whatever was not published stays unpublished that day |

```mermaid
flowchart LR
    A[RSS feeds] --> B[Pick story and write script]
    B --> C[Checks and fidelity judge]
    C -->|fails| R[Fallback: blog article]
    C -->|passes| D[Render video and audio]
    R --> D
    D --> E[Telegram preview 08:00]
    E -->|Approve or silence| F[Upload to R2]
    E -->|Edit request| D
    E -->|Swap story| B
    E -->|Veto| X[No post today]
    F --> G[Buffer 12:00]
    G --> H[TikTok, Instagram, Facebook]
```

Stories about accusations, lawsuits, investigations or security incidents are
flagged as sensitive: they are only published after an explicit Approve.

## Screenshots

The preview on Telegram with its three buttons, followed by the approval and publication messages.

![Telegram preview with the Approve, Swap story and Veto buttons, then the approved and published messages](docs/img/telegram-preview.png)

## Requirements

- Python 3.11 or 3.12
- Node 22.12 or newer
- Google Chrome or Chromium
- ffmpeg and ffprobe 4.4 or newer

Or just Docker: the image bundles all of the above.

## Configuration

All configuration and every secret come from environment variables.

```
cp .env.example .env
```

Fill in the values. `.env.example` lists every variable with a one-line
description. Three things stay outside the repository and must be provided:

| Path | What it is |
|------|------------|
| `.env` | Keys and account identifiers |
| `termos-proibidos.txt` | Banned expressions, one per line |
| `trilhas/*.mp3` | Licensed music beds (`padrao.mp3` is the fallback) |

The routine checks all of this at startup and refuses to start if anything is
missing, listing what is missing.

## Running

Dry run is the default. With `ENSAIO=1` everything happens as in production,
but Buffer receives a draft that is deleted right away and the Sunday article
is saved as a WordPress draft. Only `ENSAIO=0`, set on purpose, publishes.

Locally:

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm ci
.venv/bin/python -m rotina amostra 2026-11-28   # sample video, no Telegram, no publishing
.venv/bin/python -m rotina servir               # the daily loop
```

With Docker:

```
docker compose up -d --build
docker compose logs -f --tail 100
```

The container publishes no port and runs on its own network. State lives in
the `mff-rotina-videos-dados` volume: a SQLite registry of what happened each
day, the daily videos and the narration cache. After a restart the routine
resumes the day where it stopped and never repeats a publication attempt.

## Tests

```
.venv/bin/python -m pytest
```

The default suite needs no network and no keys. Tests marked `integracao`
call real services and are excluded by default.

## Project layout

| Module | Role |
|--------|------|
| `rotina.py`, `cli.py` | Daily loop and command line |
| `fontes.py`, `coleta.py` | Feed list and candidate collection |
| `roteiro.py`, `reparo.py` | Story choice, script, targeted rewrites |
| `travas.py`, `fidelidade.py`, `pauta.py` | Checks, fidelity judge, sensitive-story flag |
| `video.py`, `captura.mjs`, `moldes/` | HTML templates to video |
| `narracao.py`, `mixagem.py`, `audio.py` | Narration, mixing, audio fallback ladder |
| `telegram.py`, `aprovacao.py` | Telegram client and approval state machine |
| `publicacao.py`, `publicadores.py` | Publishing through R2, Buffer and WordPress |
| `registro.py`, `retomada.py` | SQLite registry and recovery after a restart |
| `config.py`, `partida.py` | Settings and startup checks |

Code, comments and the operations manual are in Portuguese. The full manual
is in [docs/README.pt-BR.md](docs/README.pt-BR.md).
