# Hugging Face Hub & Eval Contract

Clean-room operational contract for Hugging Face Hub discovery, dataset/model inspection, evaluation runs, and reproducible model cards.

## LBYL Preconditions & Fallback
- **CLI / SDK Check:** Check `hf --version` (or `huggingface-cli --version`) and `python -c "import huggingface_hub"` before running commands; check `HF_TOKEN` presence before private/write operations.
- **Fallback:** Use bounded HTTPS requests to public Hub metadata endpoints or local JSON/Parquet inspection when CLI is absent.

## Workflow & Verification Matrix
#schema:task|command_or_api|invariant|verification
Auth & Env|`hf auth whoami` (or `HF_TOKEN` env check)|Never hardcode tokens in code, logs, or cards|Confirm identity or read-only anonymous scope
Hub Search|`hf models ls` / `HfApi.list_models(limit=10)`|Verify exact `repo_id`, license, and task tag|Confirm returned `id` and `sha` exist before referencing
Dataset Check|Inspect `dataset_info` / stream first N rows|Verify split names, column types, PII/license|Log exact row count and schema without downloading full split
Training/Eval|Pin base model revision `sha`, seed, hyperparams|Report train/val split separation and seed|Record exact metric formula, sample count, and hardware
Model Card|YAML metadata (`license`, `datasets`, `metrics`)|Report only directly observed eval numbers|Validate YAML frontmatter and non-empty limitations section
