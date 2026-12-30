# Commercial Virtual Try-On (VTON) Extension Architecture

`wardrobe-api` ships under a dual license (**GNU AGPL-3.0 + Commercial License**). To keep the open-source flat-lay cutout pipeline clean while giving commercial licensees a well-defined boundary for proprietary Virtual Try-On (VTON) models, `app/vton_contract.py` defines a zero-coupling plugin contract.

## 1. Core Boundaries

| Layer | License / Scope | Responsibility |
| :--- | :--- | :--- |
| Flat-lay transparent cutout + vision precheck + dHash dedupe + taste ranking | Open-source (AGPL-3.0) | Runs out of the box with zero proprietary try-on dependencies |
| `app/vton_contract.py` (`VtonRequest`, `TryOnProvider`, `VtonRegistry`) | Open-source contract | Strict biometric consent validation, HTTPS URL checks, AI-generated content provenance metadata |
| Custom VTON Adapter (private plugin package) | Commercial extension | Calls private/licensed try-on inference model and registers into `VtonRegistry` at startup |

## 2. Mandatory Compliance Controls

Every VTON call validated via `validate_vton_request()` enforces:

1. **Explicit Biometric Consent (`user_consent_verified=True`)**: Callers must verify user portrait authorization before submitting `person_image_url`.
2. **HTTPS-Only Asset URLs**: Rejects `http://`, `file://`, and malformed URLs before entering `url_guard`.
3. **AI-Generated Provenance Metadata (`build_watermark_metadata`)**: Emits non-PII `trace_id`, `content_label`, and `generated_at` fields to comply with AI-synthesized media disclosure rules.
