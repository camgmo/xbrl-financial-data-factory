from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import os
from typing import Iterable

import pandas as pd


BANK_COMPANIES = {"av villas", "bancolombia", "popular"}

# Explicit, auditable semantic fallbacks. Exact dictionary concepts always win.
CONCEPT_ALIASES = {
    "Revenue": {
        "RevenueFromContractsWithCustomers",
        "SalesRevenueNet",
        "OperatingRevenue",
    },
    "CashAndCashEquivalents": {
        "CashCashEquivalentsAndShortTermInvestments",
    },
}

OUTPUT_COLUMNS = [
    "company",
    "period",
    "entity_type",
    "sector",
    "dictionary_sheet",
    "dictionary_row",
    "dictionary_issue",
    "financial_model_field",
    "statement",
    "ifrs_concept",
    "value",
    "source_concept",
    "context_id",
    "confidence",
    "score",
    "match_type",
    "status",
    "unit_id",
    "period_type",
    "instant",
    "start_date",
    "end_date",
    "has_dimensions",
    "dimension_count",
    "score_details",
    "source_file",
    "load_date",
]


@dataclass(frozen=True)
class DictionaryRow:
    sheet: str
    row_number: int
    ifrs_concept: str
    financial_model_field: str
    statement: str
    dictionary_issue: str = ""

    @property
    def key(self) -> tuple[str, int]:
        return self.sheet, self.row_number


@dataclass
class Candidate:
    fact: dict[str, str]
    context: dict[str, str]
    score: int
    confidence: float
    match_type: str
    score_details: dict[str, int]

    def rank(self) -> tuple[object, ...]:
        numeric = bool(self.fact["value_numeric"])
        nonzero = numeric and self.fact["value_numeric"] not in {"0", "-0"}
        return (
            self.score,
            self.confidence,
            nonzero,
            numeric,
            -int(self.context["dimension_count"] or 0),
            self.fact["context_id"],
            self.fact["value"],
        )


def normalize_statement(value: object) -> str:
    statement = str(value).strip().lower()
    if statement == "balance":
        return "Balance"
    if statement == "income":
        return "Income"
    if statement == "cash flow":
        return "Cash Flow"
    raise ValueError(f"Unsupported statement type: {value!r}")


def load_dictionary(path: Path) -> dict[str, list[DictionaryRow]]:
    result: dict[str, list[DictionaryRow]] = {}
    for sheet in ("Industry_Master", "Bank_Master"):
        frame = pd.read_excel(path, sheet_name=sheet)
        required = {"ifrs_concept", "financial_model_field", "statement"}
        missing = required.difference(frame.columns)
        if missing:
            raise ValueError(f"{sheet} is missing columns: {sorted(missing)}")

        prepared = []
        for index, record in frame.iterrows():
            if pd.isna(record["ifrs_concept"]):
                continue
            concept = str(record["ifrs_concept"]).strip()
            if pd.isna(record["financial_model_field"]):
                model_field = f"unmapped__{concept}"
                issue = "missing_financial_model_field"
            else:
                model_field = str(record["financial_model_field"]).strip()
                issue = ""
            prepared.append(
                (
                    index,
                    concept,
                    model_field,
                    normalize_statement(record["statement"]),
                    issue,
                )
            )

        model_field_counts: dict[str, int] = {}
        for _, _, model_field, _, _ in prepared:
            model_field_counts[model_field] = model_field_counts.get(model_field, 0) + 1

        rows = []
        for index, concept, model_field, statement, issue in prepared:
            if model_field_counts[model_field] > 1:
                issue = (
                    f"{issue};duplicate_financial_model_field"
                    if issue
                    else "duplicate_financial_model_field"
                )
            rows.append(
                DictionaryRow(
                    sheet=sheet,
                    row_number=index + 2,
                    ifrs_concept=concept,
                    financial_model_field=model_field,
                    statement=statement,
                    dictionary_issue=issue,
                )
            )
        result[sheet] = rows
    return result


def master_sheet_for_company(company: str) -> str:
    return "Bank_Master" if company in BANK_COMPANIES else "Industry_Master"


def parse_period(period: str) -> tuple[int, int]:
    normalized = period.strip().lower()
    if len(normalized) != 6 or normalized[1] != "q":
        raise ValueError(f"Unsupported filing period: {period!r}")
    quarter = int(normalized[0])
    year = int(normalized[2:])
    if quarter not in {1, 2, 3, 4}:
        raise ValueError(f"Unsupported filing quarter: {period!r}")
    return quarter, year


def expected_dates(period: str, statement: str) -> tuple[str, set[str]]:
    quarter, year = parse_period(period)
    end_month_day = {
        1: (3, 31),
        2: (6, 30),
        3: (9, 30),
        4: (12, 31),
    }
    end = date(year, *end_month_day[quarter])

    if statement == "Balance":
        return end.isoformat(), set()

    # Income and cash-flow statements use cumulative year-to-date contexts.
    boundary = date(year - 1, 12, 31)

    # Filers use either the prior period end or the following calendar day.
    starts = {boundary.isoformat(), (boundary + timedelta(days=1)).isoformat()}
    return end.isoformat(), starts


def score_candidate(
    dictionary_row: DictionaryRow,
    fact: dict[str, str],
    context: dict[str, str],
    match_type: str,
) -> Candidate:
    target_end, expected_starts = expected_dates(
        fact["period"],
        dictionary_row.statement,
    )
    details: dict[str, int] = {}

    if match_type == "exact":
        details["concept_match"] = 400
        concept_confidence = 1.0
    else:
        details["concept_match"] = 250
        concept_confidence = 0.7

    expected_period_type = (
        "instant" if dictionary_row.statement == "Balance" else "duration"
    )
    details["period_type"] = (
        200 if context["period_type"] == expected_period_type else -250
    )

    actual_end = (
        context["instant"]
        if dictionary_row.statement == "Balance"
        else context["end_date"]
    )
    details["target_end"] = 300 if actual_end == target_end else -300

    if dictionary_row.statement != "Balance":
        details["target_start"] = (
            220 if context["start_date"] in expected_starts else -120
        )

    dimension_count = int(context["dimension_count"] or 0)
    details["dimensions"] = 180 if dimension_count == 0 else -120 - 20 * dimension_count

    if fact["is_nil"].lower() == "true":
        details["value"] = -400
    elif fact["value_numeric"]:
        details["value"] = 100
    else:
        details["value"] = -100

    if fact["value_numeric"] and fact["value_numeric"] not in {"0", "-0"}:
        details["nonzero_tiebreak"] = 10

    details["unit"] = 20 if fact["unit_id"] else 0
    score = sum(details.values())

    confidence = concept_confidence
    if context["period_type"] != expected_period_type:
        confidence -= 0.25
    if actual_end != target_end:
        confidence -= 0.25
    if dictionary_row.statement != "Balance" and context["start_date"] not in expected_starts:
        confidence -= 0.15
    if dimension_count:
        confidence -= 0.20
    if not fact["value_numeric"]:
        confidence -= 0.20
    if fact["is_nil"].lower() == "true":
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))

    return Candidate(
        fact=fact,
        context=context,
        score=score,
        confidence=confidence,
        match_type=match_type,
        score_details=details,
    )


def build_concept_lookup(
    dictionary_rows: Iterable[DictionaryRow],
) -> dict[str, list[tuple[DictionaryRow, str]]]:
    lookup: dict[str, list[tuple[DictionaryRow, str]]] = {}
    for row in dictionary_rows:
        lookup.setdefault(row.ifrs_concept, []).append((row, "exact"))
        for alias in CONCEPT_ALIASES.get(row.ifrs_concept, set()):
            lookup.setdefault(alias, []).append((row, "alias"))
    return lookup


def load_contexts(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    contexts = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            key = row["source_file"], row["context_id"]
            if key in contexts:
                raise ValueError(f"Duplicate context key: {key}")
            contexts[key] = row
    return contexts


def select_candidates(
    facts_path: Path,
    contexts: dict[tuple[str, str], dict[str, str]],
    dictionaries: dict[str, list[DictionaryRow]],
) -> tuple[
    dict[tuple[str, tuple[str, int]], Candidate],
    dict[str, dict[str, str]],
]:
    lookups = {
        sheet: build_concept_lookup(rows)
        for sheet, rows in dictionaries.items()
    }
    selected: dict[tuple[str, tuple[str, int]], Candidate] = {}
    filings: dict[str, dict[str, str]] = {}

    csv.field_size_limit(2_147_483_647)
    with facts_path.open(encoding="utf-8-sig", newline="") as handle:
        for fact in csv.DictReader(handle):
            source_file = fact["source_file"]
            filings.setdefault(
                source_file,
                {
                    "company": fact["company"],
                    "period": fact["period"],
                    "source_file": source_file,
                },
            )

            sheet = master_sheet_for_company(fact["company"])
            matches = lookups[sheet].get(fact["concept"])
            if not matches:
                continue

            context_key = source_file, fact["context_id"]
            context = contexts.get(context_key)
            if context is None:
                raise ValueError(f"Missing context for fact: {context_key}")

            for dictionary_row, match_type in matches:
                candidate = score_candidate(
                    dictionary_row,
                    fact,
                    context,
                    match_type,
                )
                selection_key = source_file, dictionary_row.key
                current = selected.get(selection_key)
                if current is None or candidate.rank() > current.rank():
                    selected[selection_key] = candidate

    return selected, filings


def result_row(
    filing: dict[str, str],
    dictionary_row: DictionaryRow,
    candidate: Candidate | None,
    load_date: str,
) -> dict[str, object]:
    entity_type = "bank" if dictionary_row.sheet == "Bank_Master" else "industry"
    base = {
        **filing,
        "entity_type": entity_type,
        "sector": "",
        "dictionary_sheet": dictionary_row.sheet,
        "dictionary_row": dictionary_row.row_number,
        "dictionary_issue": dictionary_row.dictionary_issue,
        "financial_model_field": dictionary_row.financial_model_field,
        "statement": dictionary_row.statement,
        "ifrs_concept": dictionary_row.ifrs_concept,
        "load_date": load_date,
    }

    if candidate is None:
        return {
            **base,
            "value": "",
            "source_concept": "",
            "context_id": "",
            "confidence": "0.00",
            "score": "",
            "match_type": "",
            "status": "missing",
            "unit_id": "",
            "period_type": "",
            "instant": "",
            "start_date": "",
            "end_date": "",
            "has_dimensions": "",
            "dimension_count": "",
            "score_details": "{}",
        }

    return {
        **base,
        "value": candidate.fact["value_numeric"],
        "source_concept": candidate.fact["concept"],
        "context_id": candidate.fact["context_id"],
        "confidence": f"{candidate.confidence:.2f}",
        "score": candidate.score,
        "match_type": candidate.match_type,
        "status": "selected" if candidate.fact["value_numeric"] else "non_numeric",
        "unit_id": candidate.fact["unit_id"],
        "period_type": candidate.context["period_type"],
        "instant": candidate.context["instant"],
        "start_date": candidate.context["start_date"],
        "end_date": candidate.context["end_date"],
        "has_dimensions": candidate.context["has_dimensions"],
        "dimension_count": candidate.context["dimension_count"],
        "score_details": json.dumps(
            candidate.score_details,
            sort_keys=True,
            separators=(",", ":"),
        ),
    }


def temporary_output_path(output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(
        prefix=f".{output_path.name}.",
        suffix=".tmp",
        dir=output_path.parent,
    )
    os.close(handle)
    return Path(name)


def write_results(
    output_path: Path,
    filings: dict[str, dict[str, str]],
    dictionaries: dict[str, list[DictionaryRow]],
    selected: dict[tuple[str, tuple[str, int]], Candidate],
    load_date: str,
) -> tuple[int, int, int]:
    temp_path = temporary_output_path(output_path)
    row_count = 0
    matched_count = 0
    numeric_count = 0
    try:
        with temp_path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=OUTPUT_COLUMNS)
            writer.writeheader()
            for source_file in sorted(filings):
                filing = filings[source_file]
                sheet = master_sheet_for_company(filing["company"])
                for dictionary_row in dictionaries[sheet]:
                    candidate = selected.get((source_file, dictionary_row.key))
                    writer.writerow(
                        result_row(
                            filing,
                            dictionary_row,
                            candidate,
                            load_date,
                        )
                    )
                    row_count += 1
                    matched_count += candidate is not None
                    numeric_count += (
                        candidate is not None
                        and bool(candidate.fact["value_numeric"])
                    )
        temp_path.replace(output_path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return row_count, matched_count, numeric_count


def parse_args() -> argparse.Namespace:
    base_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(
        description="Select one scored XBRL fact per master dictionary row and filing."
    )
    parser.add_argument("--facts", type=Path, default=base_dir / "facts.csv")
    parser.add_argument(
        "--contexts",
        type=Path,
        default=base_dir / "context_metadata.csv",
    )
    parser.add_argument(
        "--dictionary",
        type=Path,
        default=base_dir / "master_dictionary.xlsx",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=base_dir / "financial_facts.csv",
    )
    parser.add_argument(
        "--load-date",
        default=date.today().isoformat(),
        help="Audit date written to every output row.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    dictionaries = load_dictionary(args.dictionary)
    contexts = load_contexts(args.contexts)
    selected, filings = select_candidates(
        args.facts,
        contexts,
        dictionaries,
    )
    row_count, matched_count, numeric_count = write_results(
        args.output,
        filings,
        dictionaries,
        selected,
        args.load_date,
    )

    print(f"Filings: {len(filings)}")
    print(f"Output rows: {row_count}")
    print(f"Matched rows: {matched_count}")
    print(f"Numeric selections: {numeric_count}")
    print(f"Non-numeric matches: {matched_count - numeric_count}")
    print(f"Missing rows: {row_count - matched_count}")
    print(f"Output: {args.output.resolve()}")


if __name__ == "__main__":
    main()
