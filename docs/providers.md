# Pluggable Providers Guide

`wardrobe-api` decouples image generation and vision analysis via `app/providers/base.py` (`BaseProvider`) and `app/providers/registry.py`.

## Built-in Providers

| `PROVIDER` value | Module | Description |
| :--- | :--- | :--- |
| `arcai` (default) | `app/providers/arcai.py` | Default multi-channel vision fallback + transparent garment generation |
| `openai_compat` | `app/providers/openai_compat.py` | Any HTTPS OpenAI-compatible `/images/edits` + `/chat/completions` endpoint with built-in Pillow studio background matting (`app/alpha_matte.py`) |

## Adding a Custom Provider
1. Create `app/providers/<your_provider>.py` subclassing `BaseProvider` and implement `analyze_cloth` and `generate_transparent`.
2. Read all endpoints and keys exclusively from environment variables (enforce HTTPS, never hardcode real hosts).
3. Register the class in `app/providers/registry.py`.
4. Add offline `httpx.MockTransport` unit tests under `tests/`.
