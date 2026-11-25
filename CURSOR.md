# Using this repository with Cursor

<!-- Derived from skills/docs-first-planner/references/tree/l0-kernel-invariants.md -->

This project ships a **scoped Cursor project rule** at [`.cursor/rules/forensic-audit.mdc`](.cursor/rules/forensic-audit.mdc) generated from the L0 kernel (`skills/docs-first-planner/references/tree/l0-kernel-invariants.md`).

- **Scoped activation (`alwaysApply: false`):** Automatically attaches via `globs: ["docs/**", "skills/**", "mcp/**", "hooks/**", ".agents/**"]` so unrelated folders pay zero token overhead.
- **Full progressive skills:** Load detailed phases on demand with `compress_context(file_path="skill-tree")` / `skill:<node>` or copy `skills/` into another workspace.
- **Source of truth:** Derived from [`l0-kernel-invariants.md`](skills/docs-first-planner/references/tree/l0-kernel-invariants.md).
