from __future__ import annotations

import argparse
import csv
import json
import os
from decimal import Decimal, InvalidOperation
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET


XBRLI_NAMESPACE = "http://www.xbrl.org/2003/instance"
XBRLDI_NAMESPACE = "http://xbrl.org/2006/xbrldi"
XSI_NAMESPACE = "http://www.w3.org/2001/XMLSchema-instance"
XML_NAMESPACE = "http://www.w3.org/XML/1998/namespace"

FACT_COLUMNS = [
    "company",
    "period",
    "source_file",
    "concept",
    "concept_namespace",
    "value",
    "value_numeric",
    "is_nil",
    "context_id",
    "unit_id",
    "decimals",
    "precision",
    "xml_lang",
]

CONTEXT_COLUMNS = [
    "company",
    "period",
    "source_file",
    "context_id",
    "entity_identifier",
    "entity_scheme",
    "period_type",
    "instant",
    "start_date",
    "end_date",
    "has_dimensions",
    "dimension_count",
    "dimensions_json",
]


def split_tag(tag: str) -> tuple[str, str]:
    if tag.startswith("{"):
        namespace, local_name = tag[1:].split("}", 1)
        return namespace, local_name
    return "", tag


def child_text(parent: ET.Element, namespace: str, local_name: str) -> str:
    child = parent.find(f"{{{namespace}}}{local_name}")
    return (child.text or "").strip() if child is not None else ""


def normalize_numeric_value(value: str) -> str:
    candidate = value.strip()
    if not candidate:
        return ""

    try:
        return format(Decimal(candidate), "f")
    except InvalidOperation:
        return ""


def filing_metadata(path: Path, base_dir: Path) -> dict[str, str]:
    relative_path = path.relative_to(base_dir)
    return {
        "company": path.stem.strip().lower(),
        "period": relative_path.parts[0] if len(relative_path.parts) > 1 else "",
        "source_file": relative_path.as_posix(),
    }


def parse_context(
    context: ET.Element,
    metadata: dict[str, str],
) -> dict[str, object]:
    entity = context.find(f"{{{XBRLI_NAMESPACE}}}entity")
    identifier = (
        entity.find(f"{{{XBRLI_NAMESPACE}}}identifier")
        if entity is not None
        else None
    )
    period = context.find(f"{{{XBRLI_NAMESPACE}}}period")

    instant = child_text(period, XBRLI_NAMESPACE, "instant") if period is not None else ""
    start_date = (
        child_text(period, XBRLI_NAMESPACE, "startDate") if period is not None else ""
    )
    end_date = (
        child_text(period, XBRLI_NAMESPACE, "endDate") if period is not None else ""
    )

    if instant:
        period_type = "instant"
    elif start_date or end_date:
        period_type = "duration"
    else:
        period_type = "forever"

    dimensions = []
    for member in context.iter():
        _, local_name = split_tag(member.tag)
        if local_name not in {"explicitMember", "typedMember"}:
            continue

        dimension = member.attrib.get("dimension", "")
        member_value = "".join(member.itertext()).strip()
        dimensions.append(
            {
                "dimension": dimension,
                "member": member_value,
                "type": "explicit" if local_name == "explicitMember" else "typed",
            }
        )

    return {
        **metadata,
        "context_id": context.attrib.get("id", ""),
        "entity_identifier": (identifier.text or "").strip() if identifier is not None else "",
        "entity_scheme": identifier.attrib.get("scheme", "") if identifier is not None else "",
        "period_type": period_type,
        "instant": instant,
        "start_date": start_date,
        "end_date": end_date,
        "has_dimensions": bool(dimensions),
        "dimension_count": len(dimensions),
        "dimensions_json": json.dumps(
            dimensions,
            ensure_ascii=True,
            separators=(",", ":"),
        ),
    }


def parse_fact(
    element: ET.Element,
    metadata: dict[str, str],
) -> dict[str, object] | None:
    context_id = element.attrib.get("contextRef")
    if context_id is None:
        return None

    namespace, concept = split_tag(element.tag)
    value = "".join(element.itertext()).strip()
    is_nil = element.attrib.get(f"{{{XSI_NAMESPACE}}}nil", "").lower() == "true"

    if not value and not is_nil:
        return None

    return {
        **metadata,
        "concept": concept,
        "concept_namespace": namespace,
        "value": value,
        "value_numeric": normalize_numeric_value(value),
        "is_nil": is_nil,
        "context_id": context_id,
        "unit_id": element.attrib.get("unitRef", ""),
        "decimals": element.attrib.get("decimals", ""),
        "precision": element.attrib.get("precision", ""),
        "xml_lang": element.attrib.get(f"{{{XML_NAMESPACE}}}lang", ""),
    }


def extract_filing(
    path: Path,
    base_dir: Path,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    metadata = filing_metadata(path, base_dir)
    root = ET.parse(path).getroot()

    contexts = []
    facts = []

    for element in root.iter():
        namespace, local_name = split_tag(element.tag)
        if namespace == XBRLI_NAMESPACE and local_name == "context":
            contexts.append(parse_context(element, metadata))
            continue

        fact = parse_fact(element, metadata)
        if fact is not None:
            facts.append(fact)

    return facts, contexts


def discover_filings(base_dir: Path) -> list[Path]:
    return sorted(
        path
        for path in base_dir.rglob("*.xbrl")
        if path.is_file()
    )


def temporary_output_path(output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(
        prefix=f".{output_path.name}.",
        suffix=".tmp",
        dir=output_path.parent,
    )
    os.close(handle)
    return Path(name)


def run_batch(
    base_dir: Path,
    facts_output: Path,
    contexts_output: Path,
    limit: int | None = None,
) -> tuple[int, int, int]:
    filings = discover_filings(base_dir)
    if limit is not None:
        filings = filings[:limit]
    if not filings:
        raise FileNotFoundError(f"No .xbrl files found under {base_dir}")

    facts_temp = temporary_output_path(facts_output)
    contexts_temp = temporary_output_path(contexts_output)
    fact_count = 0
    context_count = 0

    try:
        with facts_temp.open("w", newline="", encoding="utf-8-sig") as facts_file, (
            contexts_temp.open("w", newline="", encoding="utf-8-sig")
        ) as contexts_file:
            facts_writer = csv.DictWriter(facts_file, fieldnames=FACT_COLUMNS)
            contexts_writer = csv.DictWriter(contexts_file, fieldnames=CONTEXT_COLUMNS)
            facts_writer.writeheader()
            contexts_writer.writeheader()

            for index, filing in enumerate(filings, start=1):
                facts, contexts = extract_filing(filing, base_dir)
                facts_writer.writerows(facts)
                contexts_writer.writerows(contexts)
                fact_count += len(facts)
                context_count += len(contexts)
                print(
                    f"[{index}/{len(filings)}] {filing.relative_to(base_dir)}: "
                    f"{len(facts)} facts, {len(contexts)} contexts"
                )

        facts_temp.replace(facts_output)
        contexts_temp.replace(contexts_output)
    except Exception:
        facts_temp.unlink(missing_ok=True)
        contexts_temp.unlink(missing_ok=True)
        raise

    return len(filings), fact_count, context_count


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract normalized facts and contexts from all XBRL filings."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Directory containing quarter folders with .xbrl files.",
    )
    parser.add_argument(
        "--facts-output",
        type=Path,
        default=Path("facts.csv"),
        help="Combined fact output path.",
    )
    parser.add_argument(
        "--contexts-output",
        type=Path,
        default=Path("context_metadata.csv"),
        help="Combined context output path.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Process only the first N filings for a quick validation run.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    base_dir = args.input_dir.resolve()
    facts_output = args.facts_output.resolve()
    contexts_output = args.contexts_output.resolve()

    filing_count, fact_count, context_count = run_batch(
        base_dir=base_dir,
        facts_output=facts_output,
        contexts_output=contexts_output,
        limit=args.limit,
    )

    print()
    print(f"Processed filings: {filing_count}")
    print(f"Extracted facts: {fact_count}")
    print(f"Extracted contexts: {context_count}")
    print(f"Facts output: {facts_output}")
    print(f"Contexts output: {contexts_output}")


if __name__ == "__main__":
    main()
