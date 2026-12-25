# Northlight ❄️

**Your personal agent in a snow globe** — built for Fly.io Hack-mas 2026.

Live demo: https://hackmas-northlight-calew.sprites.app
(one click on **"Try the 60-second demo"**)

## What it does

Dump everything competing for your attention. Northlight:

1. **Remembers** — every brief is stored on its Sprite's persistent disk, so it
   survives sleep and wake cycles and can reference your previous headlines.
2. **Looks outside** — if you name a GitHub repo, it reads live public signals
   (stars, open issues/PRs, latest activity) before deciding.
3. **Reasons through a Sprites connector** — model calls go through the
   managed OpenRouter connector gateway. The credential lives in the Fly.io
   organization, never inside the Sprite, and the connector policy only admits
   Sprites named `hackmas-*` and only the chat/models endpoints.
4. **Hands you exactly three first moves** — each with a why, a literal
   2-minute first step, and a time box that fits the minutes you actually have,
   plus a copy-paste message to unblock one move and one honest watchout.

Not another chatbot: one input, one decision, memory that persists while the
agent sleeps.

## Architecture

- **One Sprite**: 1 CPU, 1 GB RAM, 10 GB disk, public URL, auto-idle after
  60 s. It wakes on the next HTTP request with its files intact.
- **One Python file, stdlib only** (`app/server.py`): HTTP server, memory,
  GitHub signals, connector client, rate limits. No dependencies to install,
  so cold starts stay tiny and cheap.
- **Connector**: managed OpenRouter (`POST /v1/oauth/connections/provision`),
  access policy `name_prefix: hackmas-`, allowed endpoints
  `/v1/chat/completions` and `/v1/models`. Free models only, so model cost is
  $0; a deterministic offline fallback keeps the demo answering if free-model
  pools are rate-limited.
- **Guardrails**: 8 briefs/hour/IP, 80/day global, 3,000-char input cap,
  escaped output, no secrets served.

## Run it yourself

```sh
# In a Sprite (or anywhere with the gateway reachable):
OPENROUTER_GATEWAY_URL=http://sprite.internal/v1/gateway/openrouter/<connection_id> \
  python3 app/server.py   # listens on :8080
```

Register it as the Sprite's `http` service (port 8080, restart always) so the
Sprite URL wakes it on demand.

## Cost

Free Fly.io plan, no card. Sprite usage is metered only while awake
(1 CPU / 1 GB, 60 s idle timeout); model calls use free OpenRouter models
through the managed connector ($0 observed per brief).
