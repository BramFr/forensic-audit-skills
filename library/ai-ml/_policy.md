# AI/ML Hub Library Policy
- **Gate:** Activate for Hugging Face Hub datasets, model cards, fine-tuning, or evaluation tasks (`AI_ML_Hub`).
- **LBYL & Zero-NPX:** Check `hf --version` / `huggingface-cli --version` or `huggingface_hub` import before invoking CLI/SDK commands; never fabricate model IDs, metrics, or benchmark numbers.
- **Credential Hygiene:** Read tokens only from environment (`HF_TOKEN`); never log or commit credentials.
