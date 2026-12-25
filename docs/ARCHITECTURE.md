# Architecture

The initial system is a small local pipeline:

```text
machine YAML -> local input directory -> SHA-256 inventory
            -> immutable originals -> optional manual crop -> processed PNG
            -> metadata CSV / JSON -> master ZIP
```

The design separates reusable code from machine identity. Machine configurations live in `configs/machines/`. Each asset has a source-path list, cryptographic hash, edition verification state and license verification state. A future adapter may add URLs, date, rights and extraction evidence to the manifest.

The first implementation deliberately does not pretend to detect boundaries, identify hardware, or fetch online images. For the next phase split code into discovery providers, acquisition services, image processing, catalog, and CLI, maintaining backwards-compatible manifest migrations.

## Interface contract (v0)

`metadata/assets.json`: array of unique byte-identical originals. Keys: `id`, `sha256`, `original` (relative path), `source_paths`, `width`, `height`, `acquired_at`, `edition` (unverified by default), `license` (unknown by default), `processed` and optional `crop`.

**Do not assume this exploratory v0 schema is the final VPX-MCP interchange format.** Phase 8 introduces versioned JSON schemas for that purpose.

## Security / legal

Workspace paths must be relative and not traverse parent directories. Source material is copied; it is never modified in place. Outputs are under a Git-ignored location. Third-party licenses must be investigated before distribution. ZIP packaging does not confer distribution rights.
