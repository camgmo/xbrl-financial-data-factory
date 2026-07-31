from pathlib import Path
import unittest

from score_candidates import (
    Candidate,
    DictionaryRow,
    expected_dates,
    load_dictionary,
    score_candidate,
)


def fact(**overrides: str) -> dict[str, str]:
    row = {
        "period": "2q2023",
        "concept": "Revenue",
        "value": "100",
        "value_numeric": "100",
        "is_nil": "False",
        "context_id": "current",
        "unit_id": "COP",
    }
    row.update(overrides)
    return row


def context(**overrides: str) -> dict[str, str]:
    row = {
        "period_type": "duration",
        "instant": "",
        "start_date": "2022-12-31",
        "end_date": "2023-06-30",
        "has_dimensions": "False",
        "dimension_count": "0",
    }
    row.update(overrides)
    return row


class ScoreCandidatesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.income = DictionaryRow(
            sheet="Industry_Master",
            row_number=71,
            ifrs_concept="Revenue",
            financial_model_field="Net operating revenues",
            statement="Income",
        )

    def test_expected_dates_use_year_to_date_for_duration_statements(self) -> None:
        self.assertEqual(
            expected_dates("3q2023", "Income"),
            ("2023-09-30", {"2022-12-31", "2023-01-01"}),
        )
        self.assertEqual(
            expected_dates("3q2023", "Cash Flow"),
            ("2023-09-30", {"2022-12-31", "2023-01-01"}),
        )

    def test_ideal_exact_candidate_has_full_confidence(self) -> None:
        candidate = score_candidate(
            self.income,
            fact(),
            context(),
            "exact",
        )
        self.assertEqual(candidate.confidence, 1.0)
        self.assertGreater(candidate.score, 1000)

    def test_dimensions_and_wrong_duration_are_penalized(self) -> None:
        ideal = score_candidate(self.income, fact(), context(), "exact")
        weak = score_candidate(
            self.income,
            fact(context_id="segment"),
            context(
                start_date="2022-12-31",
                has_dimensions="True",
                dimension_count="2",
            ),
            "exact",
        )
        self.assertGreater(ideal.rank(), weak.rank())
        self.assertLess(weak.confidence, ideal.confidence)

    def test_nonzero_wins_duplicate_context_tie(self) -> None:
        zero: Candidate = score_candidate(
            self.income,
            fact(value="0", value_numeric="0"),
            context(),
            "exact",
        )
        nonzero: Candidate = score_candidate(
            self.income,
            fact(value="100", value_numeric="100"),
            context(),
            "exact",
        )
        self.assertGreater(nonzero.rank(), zero.rank())

    def test_dictionary_quality_issues_are_preserved(self) -> None:
        dictionaries = load_dictionary(
            Path("master_dictionary.xlsx")
        )
        industry_issue = [
            row
            for row in dictionaries["Industry_Master"]
            if row.ifrs_concept == "AdjustmentsForReconcileProfitLoss"
        ][0]
        self.assertEqual(
            industry_issue.financial_model_field,
            "unmapped__AdjustmentsForReconcileProfitLoss",
        )
        self.assertEqual(
            industry_issue.dictionary_issue,
            "missing_financial_model_field",
        )

        duplicate_rows = [
            row
            for row in dictionaries["Bank_Master"]
            if row.financial_model_field
            == "Cash flows from used in financing activities"
        ]
        self.assertEqual(len(duplicate_rows), 2)
        self.assertTrue(
            all(
                row.dictionary_issue == "duplicate_financial_model_field"
                for row in duplicate_rows
            )
        )


if __name__ == "__main__":
    unittest.main()
