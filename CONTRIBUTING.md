# Contributing / 参与贡献

Thanks for contributing to `wardrobe-api`!

## Development & Tests
```bash
python -m venv .venv
pip install -r requirements.txt pytest
python -m pytest -v
```

## Guidelines
- Never commit `.env`, real API keys, signing secrets, or hardcoded upstream hosts.
- Preserve SSRF protections (`app/url_guard.py`), HMAC token replay defenses (`app/auth.py`), and alpha validation (`app/png_check.py`).
- Add regression tests under `tests/` for any new route, provider, or security fix.
- Update `CHANGELOG.md` and the compatibility table in `README.md` / `README_zh.md` if the `/v1/wardrobe/*` contract changes.

## License & Contributor Grant
This project is dual-licensed under [GNU AGPL-3.0](./LICENSE) and a [commercial license](./COMMERCIAL-LICENSE.md). By submitting a pull request you agree that your contribution is licensed under AGPL-3.0 and grant the copyright holder a perpetual, worldwide, royalty-free, irrevocable license to include it in commercially licensed versions, while retaining your copyright.
