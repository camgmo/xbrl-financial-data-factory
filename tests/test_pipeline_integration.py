from pathlib import Path
import tempfile
import unittest

import pandas as pd

from extract_xbrl_facts import run_batch
from organize_company_financials import (
    build_statement_tables,
    select_company,
    write_csvs,
)
from score_candidates import (
    load_contexts,
    load_dictionary,
    select_candidates,
    write_results,
)


SAMPLE_XBRL = """\
<?xml version="1.0" encoding="UTF-8"?>
<xbrli:xbrl
    xmlns:xbrli="http://www.xbrl.org/2003/instance"
    xmlns:ifrs="https://xbrl.ifrs.org/taxonomy/2023-03-23/ifrs-full">
  <xbrli:context id="balance_current">
    <xbrli:entity>
      <xbrli:identifier scheme="example">issuer-1</xbrli:identifier>
    </xbrli:entity>
    <xbrli:period>
      <xbrli:instant>2023-06-30</xbrli:instant>
    </xbrli:period>
  </xbrli:context>
  <xbrli:context id="income_ytd">
    <xbrli:entity>
      <xbrli:identifier scheme="example">issuer-1</xbrli:identifier>
    </xbrli:entity>
    <xbrli:period>
      <xbrli:startDate>2023-01-01</xbrli:startDate>
      <xbrli:endDate>2023-06-30</xbrli:endDate>
    </xbrli:period>
  </xbrli:context>
  <ifrs:CashAndCashEquivalents contextRef="balance_current" unitRef="COP" decimals="0">
    1500
  </ifrs:CashAndCashEquivalents>
  <ifrs:Revenue contextRef="income_ytd" unitRef="COP" decimals="0">
    9200
  </ifrs:Revenue>
</xbrli:xbrl>
"""


class PipelineIntegrationTest(unittest.TestCase):
    def test_extract_score_and_report_pipeline_without_download(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir)
            filing_dir = workspace / "2q2023"
            filing_dir.mkdir()
            (filing_dir / "example.xbrl").write_text(SAMPLE_XBRL, encoding="utf-8")

            facts_path = workspace / "facts.csv"
            contexts_path = workspace / "context_metadata.csv"
            financial_facts_path = workspace / "financial_facts.csv"
            reports_dir = workspace / "reports"

            filing_count, fact_count, context_count = run_batch(
                workspace,
                facts_path,
                contexts_path,
            )
            self.assertEqual((filing_count, fact_count, context_count), (1, 2, 2))

            dictionaries = load_dictionary(Path("master_dictionary.xlsx"))
            contexts = load_contexts(contexts_path)
            selected, filings = select_candidates(facts_path, contexts, dictionaries)
            _, matched_count, numeric_count = write_results(
                financial_facts_path,
                filings,
                dictionaries,
                selected,
                load_date="2026-07-30",
            )
            self.assertGreaterEqual(matched_count, 2)
            self.assertEqual(numeric_count, matched_count)

            financial_facts = pd.read_csv(financial_facts_path)
            selected_rows = financial_facts[financial_facts["status"] == "selected"]
            values_by_field = dict(
                zip(
                    selected_rows["financial_model_field"],
                    selected_rows["value"],
                )
            )
            self.assertEqual(values_by_field["Cash"], 1500)
            self.assertEqual(values_by_field["Net operating revenues"], 9200)

            company_frame = select_company(financial_facts, "example")
            tables = build_statement_tables(company_frame)
            write_csvs(reports_dir, tables, company_frame, "example")

            balance_report = pd.read_csv(reports_dir / "example_balance.csv")
            income_report = pd.read_csv(reports_dir / "example_income.csv")
            self.assertEqual(
                balance_report.loc[
                    balance_report["financial_model_field"] == "Cash",
                    "2q2023",
                ].iloc[0],
                1500,
            )
            self.assertEqual(
                income_report.loc[
                    income_report["financial_model_field"]
                    == "Net operating revenues",
                    "2q2023",
                ].iloc[0],
                9200,
            )
            self.assertTrue((reports_dir / "example_audit.csv").exists())


if __name__ == "__main__":
    unittest.main()
