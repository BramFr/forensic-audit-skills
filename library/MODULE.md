---
summary: Zero-NPX clean-room skill-library catalog (14 skills across 6 categories + upgrade-skill) served via context-compressor.
keywords: [library, skill-library, zero-npx, registry, upgrade-skill]
depends_on: [mcp/context-compressor]
status: done
---
# library

## Purpose
Biedt een gecontroleerde, schone-kamer (`clean-room`) referentiecatalogus van 14 externe domeinvaardigheden verdeeld over 6 categorieën (`visual`, `security`, `browser`, `office-docs`, `ai-ml`, `infra-db-ops`) plus `upgrade-skill`, gepind op commit-SHA in `library/registry.yaml` en in 1-2 stappen ontsloten via `compress_context` (`library-tree`, `library:<cat>`, `library:<cat>/<skill>`, `library:search`, `library:upgrade`) zonder `npx`/`npm`-aanroep tijdens uitvoering.

## Boundaries
- **Does**: Houdt compacte categorie-indexen (`<= 2.500 B`), categorie-policies (`<= 800 B`), schone-kamer skill-bladen (`<= 2.650 B`) en een machine-leesbare `library/registry.yaml` bij buiten `skills/**` zodat `skills/**` onder `80 KB` en op `0` `INV-03`-treffers blijft.
- **Does NOT do**: Voert geen `npx`/`npm` of ongescreende upstream-code uit, bevat geen gekopieerde `CC-BY-SA-4.0`-proza en staat geen `POISON_RE`-patronen toe.
- **May depend on**: `mcp/context-compressor` (voor `library-tree` / `library:<target>` resolutie) en `scripts/sync_library.py` (stdlib beheer & validatie).

## Interfaces
- `library/index.md` (`library-tree`, `<= 1.200 B`): `#schema:category|gate|skills|sub_index|trigger_when`
- `library/registry.yaml`: 14 gepinde skill-records (`id`, `category`, `repo`, `branch`, `pinned_sha`, `spdx`, `type`, `gate`, `leaf_path`, `upstream_paths`) + `upgrade_skill`
- `library/<cat>/{_policy.md,index.md,<skill>.md}` (`library:<cat>` / `library:<cat>/<skill>` / `library:<skill>`)
- `library/upgrade-skill.md` (`library:upgrade`)

## Checks
- `Check: python -B scripts/sync_library.py --check --json -> exit 0, 14 skills, poison_hits == 0`
