# Agent instructions

This repository implements a reusable pinball image reference toolkit. Start with README.md, ROADMAP.md and docs/ARCHITECTURE.md. Preserve original bytes; do not fabricate or invent copyrighted art hidden by playfield assemblies.

## Working rules
- Follow the roadmap incrementally. Do not claim features implemented before tests prove them.
- Keep acquisition permission-aware; no login, paywall or DRM bypass. Respect robots, terms, and rate limits.
- Never commit downloaded third-party assets, ROMs, music, or copyrighted manuals; workspace/, output/, and cache/ are Git-ignored.
- Local file paths and source links are untrusted inputs. Restrict writes to configured workspace; reject path traversal.
- Use SHA-256 for bytes, versioned manifest schemas and deterministic serialization.
- Ensure unit tests and CI pass: `ruff check .`, `pytest -q`.
- On a new phase, update ROADMAP.md, docs/CODEX_PROMPTS.md, tests and documentation in the same PR.
- For AC/DC Remastered, explicitly distinguish Premium/LE from legacy AC/DC.
- No automatic PR merge or broad permission escalation unless explicitly requested for that operation.
