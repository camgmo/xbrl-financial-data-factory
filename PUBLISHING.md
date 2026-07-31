# Publishing Checklist

Use this checklist before sharing the repository with Toptal or publishing it on GitHub.

## Required Source Files

Make sure these files are included:

- `.env.example`
- `.github/workflows/tests.yml`
- `.gitignore`
- `DEMO.md`
- `LICENSE`
- `README.md`
- `PUBLISHING.md`
- `pyproject.toml`
- `requirements.txt`
- `sample_config.json`
- `master_dictionary.xlsx`
- `*.py`
- `tests/*.py`

## Do Not Commit

These are generated locally and should stay out of Git:

- `.venv/`
- `.pytest_cache/`
- `__pycache__/`
- `1q2025/`, `2q2025/`, `3q2025/`, `4q2025/`
- `facts.csv`
- `context_metadata.csv`
- `financial_facts.csv`
- `reports/`
- any `.env` file

## Pre-Publish Verification

Run:

```bash
python -m pytest
```

Expected result:

```text
12 passed
```

Optional live demo verification:

```bash
python run_pipeline.py --config sample_config.json --skip-download --format both
```

Use the non-skip version only when internet access is available:

```bash
python run_pipeline.py --config sample_config.json --format both
```

## GitHub Setup

If publishing this folder as its own repository:

```bash
git init
git add .
git commit -m "Prepare financial data factory portfolio project"
git branch -M main
git remote add origin <your-github-repo-url>
git push -u origin main
```

If publishing from the parent `Toptal` repository, add only this folder's source files and avoid ignored generated outputs.
