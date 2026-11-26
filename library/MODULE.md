---
summary: Zero-NPX clean-room skill-library catalog (14 skills across 6 categories + upgrade-skill) served via context-compressor.
keywords: [library, skill-library, zero-npx, registry, upgrade-skill]
depends_on: [mcp/context-compressor]
status: done
---
# library

## Purpose
Provides a curated clean-room reference catalog of 14 external domain skills across 6 categories (`visual`, `security`, `browser`, `office-docs`, `ai-ml`, `infra-db-ops`) plus `upgrade-skill`, pinned to upstream commit SHAs in `library/registry.yaml` and loaded in 1–2 steps via `compress_context` (`library-tree`, `library:<cat>`, `library:<cat>/<skill>`, `library:search`, `library:upgrade`) without running `npx`/`npm` at runtime.

## Boundaries
- **Does**: Maintains compact category indexes (`<= 2,500 B`), category policies (`<= 800 B`), clean-room skill leaves (`<= 2,650 B`), and machine-readable `library/registry.yaml` outside `skills/**` so `skills/**` stays under `80 KB` and at `0` `INV-03` hits.
- **Does NOT do**: Runs no `npx`/`npm` or unscreened upstream code, contains no copied `CC-BY-SA-4.0` prose, and disallows `POISON_RE` patterns.
- **May depend on**: `mcp/context-compressor` (for `library-tree` / `library:<target>` resolution) and `scripts/sync_library.py` (stdlib management and validation).

## Interfaces
- `library/index.md` (`library-tree`, `<= 1,200 B`): `#schema:category|gate|skills|sub_index|trigger_when`
- `library/registry.yaml`: 14 pinned skill records (`id`, `category`, `repo`, `branch`, `pinned_sha`, `spdx`, `type`, `gate`, `leaf_path`, `upstream_paths`) + `upgrade_skill`
- `library/<cat>/{_policy.md,index.md,<skill>.md}` (`library:<cat>` / `library:<cat>/<skill>` / `library:<skill>`)
- `library/upgrade-skill.md` (`library:upgrade`)

## Checks
- `Check: python -B scripts/sync_library.py --check --json -> exit 0, 14 skills, poison_hits == 0`
