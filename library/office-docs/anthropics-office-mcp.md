# Office Documents & MCP Builder Contract

Clean-room workflow for reliable OOXML (`.docx`, `.xlsx`, `.pptx`), `.pdf` processing, and concise MCP tool design.

## LBYL Preconditions & Fallback
- **Dependency Check:** Probe installed Python packages (`importlib.util.find_spec` for `docx`, `openpyxl`, `pptx`, `pypdf`) and optional LibreOffice (`soffice --version`) before choosing a pipeline.
- **Stdlib OOXML Fallback:** `.docx`/`.xlsx`/`.pptx` are ZIP archives containing XML; Python stdlib `zipfile` + `xml.etree.ElementTree` (with path-traversal guards) can safely inspect or extract text/metadata without external dependencies.

## Format Verification Matrix
#schema:format|primary_library|critical_invariant|post_build_check
DOCX|`python-docx` / stdlib `zipfile`|Preserve styles, headings, tables; zero raw XML corruption|Re-open with `Document()`, verify paragraph & table counts
XLSX|`openpyxl`|Use Excel formulas (not hardcoded totals); explicit number formats|Re-open, verify sheet names, formulas, zero `#REF!`/`#NAME?`
PPTX|`python-pptx`|Consistent slide master, `<= 6` bullets/slide, zero overlapping boxes|Verify slide count, text bounds, non-empty notes/titles
PDF|`pypdf` / `pymupdf`|Verify page count, extractable text layer, legible margins|Check `len(reader.pages) > 0` and sample text extraction
MCP Tool|`fastmcp` + `pydantic`|Minimal parameters, strict `extra="forbid"`, output `<= 10 KB`|Validate JSON schema `<= 3.1 KB` and test tool round-trip
