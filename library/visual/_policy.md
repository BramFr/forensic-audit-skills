# Visual Library Policy
- **Gate:** Activate only when `Visual_Deliverable = true`; pair with `skill:visual/tree` and `skill:visual/gate`.
- **Clean-room & Attribution:** Leaves under `visual/` are clean-room contracts (`UNKNOWN-MIXED` / `MIT` / `Apache-2.0`); avoid verbatim copying from upstream templates.
- **LBYL & Zero-NPX:** Check local project binaries (`node_modules/.bin`) or installed CLI executables via `shutil.which` and `--version` before running hybrid commands (never invoke `npx`/`npm`); fall back to static AST/CSS/layout audit if absent.
- **Stdout Discipline:** Capture render/DOM probes to bounded files or concise summaries; keep tool output `<= 10,240 B`.
