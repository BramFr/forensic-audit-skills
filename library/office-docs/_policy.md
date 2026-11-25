# Office-Docs & MCP Library Policy
- **Gate:** Activate for `.docx`/`.xlsx`/`.pptx`/`.pdf` generation/parsing or MCP server engineering (`Office_Docs_Or_MCP`).
- **LBYL & Zero-NPX:** Verify local Python/CLI libraries (`python-docx`, `openpyxl`, `python-pptx`, `pypdf`, `soffice`) via import/`--version` before use.
- **Clean-Room & Output Safety:** Sanitize untrusted input files, prevent ZipSlip when reading OOXML archives (`zipfile`), and verify generated artifacts by re-opening and inspecting structure/rendered pages.
