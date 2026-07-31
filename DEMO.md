# Live Demo Guide

Use this flow for a short technical demo of Financial Data Factory.

## 1. Open With The Problem

Colombian SFC XBRL filings are structured, but not analysis-ready. The same financial concept can appear multiple times with different periods, contexts, units, or dimensions.

The goal of this project is to turn those filings into financial-model-ready company histories while keeping a clear audit trail.

## 2. Show The Pipeline

```text
XBRL filings
  -> extracted facts and contexts
  -> scored financial candidates
  -> auditable financial facts
  -> Excel/CSV company reports
```

Point to the main files:

- `extract_xbrl_facts.py`
- `score_candidates.py`
- `organize_company_financials.py`
- `run_pipeline.py`
- `tests/test_pipeline_integration.py`

## 3. Prove The Code Works

```powershell
python -m pytest
```

Expected result:

```text
12 passed
```

## 4. Run The Demo Pipeline

If this is the first run and internet access is available:

```powershell
python run_pipeline.py --config sample_config.json --format both
```

For a safer live demo after the filings have already been downloaded:

```powershell
python run_pipeline.py --config sample_config.json --skip-download --format both
```

## 5. Show The Outputs

Open or preview:

- `facts.csv`
- `context_metadata.csv`
- `financial_facts.csv`
- `reports/enka_financials.xlsx`
- `reports/enka/enka_audit.csv`

Highlight that `financial_facts.csv` includes:

- selected value
- source concept
- context ID
- confidence score
- scoring details
- original source file

## 6. Closing Talking Points

- The project separates extraction, scoring, and reporting into testable stages.
- The scoring engine is explicit and auditable rather than a black box.
- The test suite includes an offline integration test, so reviewers can validate the pipeline without relying on the SFC website.
- Generated data is intentionally excluded from Git, keeping the repository clean and reproducible.
