from __future__ import annotations

import argparse
from pathlib import Path
import re

import pandas as pd


STATEMENTS = ("Balance", "Income", "Cash Flow")
METADATA_COLUMNS = [
    "dictionary_row",
    "financial_model_field",
    "ifrs_concept",
    "dictionary_issue",
]
AUDIT_COLUMNS = [
    "company",
    "period",
    "statement",
    "dictionary_row",
    "financial_model_field",
    "ifrs_concept",
    "value",
    "status",
    "confidence",
    "source_concept",
    "context_id",
    "unit_id",
    "instant",
    "start_date",
    "end_date",
    "has_dimensions",
    "source_file",
]


def period_sort_key(period: str) -> tuple[int, int]:
    match = re.fullmatch(r"([1-4])q(\d{4})", period.strip().lower())
    if not match:
        raise ValueError(f"Unsupported period format: {period!r}")
    quarter, year = match.groups()
    return int(year), int(quarter)


def available_companies(frame: pd.DataFrame) -> list[str]:
    return sorted(frame["company"].dropna().astype(str).unique())


def select_company(frame: pd.DataFrame, company: str) -> pd.DataFrame:
    requested = company.strip().casefold()
    matches = frame[
        frame["company"].astype(str).str.strip().str.casefold() == requested
    ].copy()
    if matches.empty:
        choices = ", ".join(available_companies(frame))
        raise ValueError(f"Unknown company {company!r}. Available companies: {choices}")
    return matches


def statement_table(company_frame: pd.DataFrame, statement: str) -> pd.DataFrame:
    statement_frame = company_frame[company_frame["statement"] == statement].copy()
    if statement_frame.empty:
        return pd.DataFrame(columns=METADATA_COLUMNS)

    periods = sorted(
        statement_frame["period"].dropna().astype(str).unique(),
        key=period_sort_key,
    )
    duplicates = statement_frame.duplicated(
        subset=["dictionary_row", "period"],
        keep=False,
    )
    if duplicates.any():
        duplicate_rows = statement_frame.loc[
            duplicates,
            ["dictionary_row", "period"],
        ].drop_duplicates()
        raise ValueError(
            f"Duplicate dictionary rows found for {statement}: "
            f"{duplicate_rows.to_dict(orient='records')}"
        )

    metadata = (
        statement_frame[METADATA_COLUMNS]
        .drop_duplicates(subset=["dictionary_row"])
        .set_index("dictionary_row")
    )
    values = statement_frame.pivot(
        index="dictionary_row",
        columns="period",
        values="value",
    )

    table = metadata.join(values, how="left").reset_index()
    table = table.sort_values("dictionary_row").reset_index(drop=True)
    return table[METADATA_COLUMNS + periods]


def build_statement_tables(company_frame: pd.DataFrame) -> dict[str, pd.DataFrame]:
    return {
        statement: statement_table(company_frame, statement)
        for statement in STATEMENTS
    }


def safe_filename(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", value.strip().lower())
    return normalized.strip("_") or "company"


def write_excel(
    output_path: Path,
    tables: dict[str, pd.DataFrame],
    company_frame: pd.DataFrame,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        for statement, table in tables.items():
            table.to_excel(writer, sheet_name=statement, index=False)
            worksheet = writer.sheets[statement]
            worksheet.freeze_panes = "E2"
            worksheet.auto_filter.ref = worksheet.dimensions
            worksheet.column_dimensions["A"].width = 15
            worksheet.column_dimensions["B"].width = 42
            worksheet.column_dimensions["C"].width = 52
            worksheet.column_dimensions["D"].width = 30
            for column in range(5, worksheet.max_column + 1):
                worksheet.column_dimensions[
                    worksheet.cell(row=1, column=column).column_letter
                ].width = 16
                for row in range(2, worksheet.max_row + 1):
                    worksheet.cell(row=row, column=column).number_format = "#,##0.00"

        audit = company_frame.reindex(columns=AUDIT_COLUMNS).sort_values(
            ["period", "statement", "dictionary_row"],
            key=lambda series: (
                series.map(period_sort_key)
                if series.name == "period"
                else series
            ),
        )
        audit.to_excel(writer, sheet_name="Audit", index=False)
        audit_sheet = writer.sheets["Audit"]
        audit_sheet.freeze_panes = "A2"
        audit_sheet.auto_filter.ref = audit_sheet.dimensions


def write_csvs(
    output_dir: Path,
    tables: dict[str, pd.DataFrame],
    company_frame: pd.DataFrame,
    company: str,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    prefix = safe_filename(company)
    for statement, table in tables.items():
        statement_name = safe_filename(statement)
        table.to_csv(
            output_dir / f"{prefix}_{statement_name}.csv",
            index=False,
            encoding="utf-8-sig",
        )
    company_frame.reindex(columns=AUDIT_COLUMNS).to_csv(
        output_dir / f"{prefix}_audit.csv",
        index=False,
        encoding="utf-8-sig",
    )


def parse_args() -> argparse.Namespace:
    base_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description=(
            "Organize all available financial facts for one company into "
            "Balance, Income, and Cash Flow historical tables."
        )
    )
    parser.add_argument("company", help="Company name, for example: cemargos")
    parser.add_argument(
        "--input",
        type=Path,
        default=base_dir / "financial_facts.csv",
        help="Source financial_facts.csv path.",
    )
    parser.add_argument(
        "--format",
        choices=("xlsx", "csv", "both"),
        default="xlsx",
        help="Output format. Default: xlsx.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help=(
            "Output .xlsx path, or CSV directory when --format csv. "
            "Defaults to reports/<company>_financials.xlsx or reports/<company>/."
        ),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    frame = pd.read_csv(args.input)
    company_frame = select_company(frame, args.company)
    canonical_company = str(company_frame["company"].iloc[0])
    tables = build_statement_tables(company_frame)

    base_dir = Path(__file__).resolve().parent
    prefix = safe_filename(canonical_company)
    reports_dir = base_dir / "reports"

    if args.format in {"xlsx", "both"}:
        if args.output and args.format == "xlsx":
            xlsx_path = args.output
        elif args.output and args.output.suffix.lower() == ".xlsx":
            xlsx_path = args.output
        else:
            xlsx_path = reports_dir / f"{prefix}_financials.xlsx"
        write_excel(xlsx_path, tables, company_frame)
        print(f"Excel: {xlsx_path.resolve()}")

    if args.format in {"csv", "both"}:
        if args.output and args.format == "csv":
            csv_dir = args.output
        elif args.output and not args.output.suffix:
            csv_dir = args.output
        else:
            csv_dir = reports_dir / prefix
        write_csvs(csv_dir, tables, company_frame, canonical_company)
        print(f"CSV directory: {csv_dir.resolve()}")

    print(f"Company: {canonical_company}")
    print(f"Periods: {company_frame['period'].nunique()}")
    for statement, table in tables.items():
        print(f"{statement}: {len(table)} line items")


if __name__ == "__main__":
    main()
