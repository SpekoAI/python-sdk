# Contributing to `spekoai` (Python SDK)

Thanks for your interest in contributing! PRs and issues are welcome on this
repository.

## How contributions flow

The 1.x SDK lives on the `next` branch: open PRs against `next`. `main`
still carries the 0.x releases. A `v*` tag on `next` publishes a PyPI
pre-release.

## Local development

```bash
git clone https://github.com/SpekoAI/python-sdk.git
cd python-sdk
uv sync
uv run pytest
ruff check .
```

## Style

- Write conventional commit messages (`feat:`, `fix:`, `docs:`, `chore:`).
- Prefer small, focused PRs.
- Run `ruff check .` before pushing.
- Add tests for new behavior.
