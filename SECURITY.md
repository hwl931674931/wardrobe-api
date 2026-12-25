# Security Policy / 安全策略

## Supported Versions
| Version | Supported |
| :--- | :--- |
| `master` (latest) | ✅ |
| `v0.1.x` / `v0.2.x` | ✅ |

## Reporting a Vulnerability
**Do not open a public issue for security vulnerabilities.**
Use GitHub private vulnerability reporting: **Security → Report a vulnerability**.

In scope:
- SSRF or redirect bypasses in `app/url_guard.py`
- HMAC relay/task signature verification or replay bypasses in `app/auth.py`
- Quota or rate-limit bypasses in `app/storage.py` / `app/rate_limit.py`
- Secret leakage in logs or HTTP responses
