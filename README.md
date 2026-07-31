# Financial Data Factory

Financial Data Factory is a Python pipeline that turns Colombian regulatory XBRL filings into auditable, company-level financial histories.

It demonstrates how financial-analysis judgment can be converted into reproducible software rules: reporting-period validation, context selection, dimensional-context penalties, concept matching, confidence scoring, and traceability back to each original filing.

## Why This Project Exists

XBRL is structured, but it is not analysis-ready by default. A single financial concept can appear many times in one filing with different periods, units, contexts, dimensions, segments, or disclosure scopes. Analysts still need to decide which value belongs in a financial model.

This project automates that decision process while preserving an audit trail. The output is not just a number; it includes the selected source concept, context, confidence score, scoring details, and original filing reference.

## Pipeline

```text
SFC XBRL filings
  -> facts.csv + context_metadata.csv
  -> master_dictionary.xlsx + scoring rules
  -> financial_facts.csv
  -> reports/<company>_financials.xlsx
```

## What It Demonstrates

- End-to-end data pipeline design for semi-structured financial filings
- XBRL parsing with normalized fact and context metadata
- Rule-based candidate scoring with explicit confidence signals
- Financial dictionary mapping from IFRS concepts to model line items
- Reproducible Excel/CSV report generation
- Offline unit and integration tests for extraction, scoring, and reporting
- Safe demo flow with generated datasets and downloaded filings excluded from Git

## Project Structure

| Path | Purpose |
| --- | --- |
| `run_pipeline.py` | Runs download, extraction, scoring, and reporting with one command. |
| `descargar_xbrl.py` | Downloads XBRL filings from the Superintendencia Financiera de Colombia. |
| `extract_xbrl_facts.py` | Extracts normalized facts and context metadata from XBRL files. |
| `score_candidates.py` | Scores competing facts and selects one value per dictionary row. |
| `organize_company_financials.py` | Builds company-level Excel and CSV financial reports. |
| `master_dictionary.xlsx` | Maps IFRS concepts to financial model fields. |
| `sample_config.json` | Small reproducible demo configuration. |
| `tests/` | Unit and integration tests, including an offline pipeline test. |

## Quick Start

Create and activate a virtual environment.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On macOS/Linux:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Run the test suite:

```bash
python -m pytest
```

Run the demo pipeline:

```bash
python run_pipeline.py --config sample_config.json --format both
```

After the first successful download, you can rerun the transformation and reporting steps without internet access:

```bash
python run_pipeline.py --config sample_config.json --skip-download --format both
```

## Demo Output

The demo configuration downloads ENKA filings for 2025 and writes:

- `facts.csv`
- `context_metadata.csv`
- `financial_facts.csv`
- `reports/enka_financials.xlsx`
- `reports/enka/*.csv`

These files are generated locally and intentionally excluded from Git.

## Configuration

Create a JSON config with one or more jobs:

```json
{
  "salida": ".",
  "trabajos": [
    {
      "codigo_entidad": "21",
      "tipo_entidad": "39",
      "desde": "1q2025",
      "hasta": "4q2025",
      "alcance": "consolidado",
      "nombre_archivo": "enka.xbrl"
    }
  ]
}
```

`nombre_archivo` is also used to infer the company name for report generation.

## Testing Strategy

The tests are designed to be fast and reviewer-friendly:

- Extraction tests validate normalized fact and context parsing.
- Scoring tests validate period logic, confidence scoring, duplicate handling, and dictionary quality flags.
- Reporting tests validate period sorting and statement-table shaping.
- The integration test runs extract -> score -> report using a synthetic XBRL fixture, without network access.

Run all tests with:

```bash
python -m pytest
```

## Notes

Some entity search operations may require a `SIMEV_API_KEY` environment variable. Direct downloads by known `tipo_entidad` and `codigo_entidad`, as used by `sample_config.json`, are designed to be reproducible without that key.

This is a portfolio-friendly repository: credentials, generated datasets, downloaded filings, and local reports are not committed.
