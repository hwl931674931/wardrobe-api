# Architecture & Engineering Moat (`wardrobe-api`)

`wardrobe-api` is designed as a production-grade, cost-safe image processing & personalization relay for AI Wardrobe:

1. **Idempotent, Non-Double-Billing Task State Machine**: Deterministic `task_key = HMAC(user_hash, item_id)`, `resume` reusing cached PNGs, `recreate` guarded by stable `attempt_id`, and `GENERATION_UNCERTAIN` blocking accidental double-billing.
2. **Zero-Cost Pre-Cutout Screening (`POST /v1/wardrobe/ingest-check`)**: Pure-Pillow 64-bit `dHash` duplicate detection, photo exposure/sharpness scoring, and foreground color extraction before invoking paid upstream image APIs.
3. **Defense-in-Depth Security**: Dual-key zero-downtime HMAC rotation (`RELAY_SIGNING_SECRET_PREVIOUS`), CIDR-based `TRUSTED_PROXIES` anti-IP-spoofing, full-spectrum SSRF & anti-DNS-rebinding + first-chunk PNG/JPEG/WEBP magic-byte sniffing, per-IP 401 brute-force cooldown (`AuthFailureGuard`), OWASP API headers, and offline secret-entropy auditing (`python -m app.env_doctor`).
4. **Personalization & Commercial Extension Separation**: Stateless aesthetic preference re-ranking (`POST /v1/wardrobe/taste-rank`) plus clean `TryOnProvider` VTON plugin contract (`app/vton_contract.py`) keeping AGPL-3.0 core cleanly separated from proprietary virtual try-on adapters.
5. **Reproducible Local Benchmarks**: Run `python -m app.bench_local` to measure dHash, quality analysis, color quantization, studio alpha matting, and taste ranking latency offline.
