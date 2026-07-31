from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parent


def load_companies(config_path: Path) -> list[str]:
    data = json.loads(config_path.read_text(encoding="utf-8-sig"))
    jobs = data.get("trabajos")
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("La configuración debe contener una lista no vacía 'trabajos'.")

    companies: list[str] = []
    seen: set[str] = set()
    for job in jobs:
        if not isinstance(job, dict):
            raise ValueError("Cada trabajo de la configuración debe ser un objeto JSON.")
        output_name = str(job.get("nombre_archivo", "")).strip()
        if not output_name:
            raise ValueError("Cada trabajo debe incluir 'nombre_archivo' para inferir la empresa.")
        company = Path(output_name).stem.strip().lower()
        if company and company not in seen:
            seen.add(company)
            companies.append(company)
    return companies


def run_step(command: list[str]) -> None:
    print("\n$ " + subprocess.list2cmdline(command))
    completed = subprocess.run(command, cwd=PROJECT_DIR)
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the complete Financial Data Factory pipeline."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("sample_config.json"),
        help="JSON configuration with download jobs.",
    )
    parser.add_argument(
        "--format",
        choices=("xlsx", "csv", "both"),
        default="xlsx",
        help="Output format for company financial reports.",
    )
    parser.add_argument(
        "--skip-download",
        action="store_true",
        help="Use already downloaded XBRL files and start at extraction.",
    )
    parser.add_argument(
        "--sobrescribir",
        action="store_true",
        help="Force re-download of existing XBRL files.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config_path = args.config.resolve()
    if not config_path.exists():
        raise FileNotFoundError(f"No existe el archivo de configuración: {config_path}")

    companies = load_companies(config_path)

    if not args.skip_download:
        download_command = [
            sys.executable,
            "descargar_xbrl.py",
            "--config",
            str(config_path),
        ]
        if args.sobrescribir:
            download_command.append("--sobrescribir")
        run_step(download_command)

    run_step([sys.executable, "extract_xbrl_facts.py"])
    run_step([sys.executable, "score_candidates.py"])

    for company in companies:
        run_step([
            sys.executable,
            "organize_company_financials.py",
            company,
            "--format",
            args.format,
        ])

    print("\nPipeline complete.")
    print("Reports were written under: reports/")


if __name__ == "__main__":
    main()
