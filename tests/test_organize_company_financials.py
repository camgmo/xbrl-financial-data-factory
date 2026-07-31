import unittest

import pandas as pd

from organize_company_financials import (
    period_sort_key,
    select_company,
    statement_table,
)


class OrganizeCompanyFinancialsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.frame = pd.DataFrame(
            [
                {
                    "company": "example",
                    "period": "2q2023",
                    "statement": "Balance",
                    "dictionary_row": 2,
                    "financial_model_field": "Cash",
                    "ifrs_concept": "CashAndCashEquivalents",
                    "dictionary_issue": "",
                    "value": 200,
                },
                {
                    "company": "example",
                    "period": "1q2023",
                    "statement": "Balance",
                    "dictionary_row": 2,
                    "financial_model_field": "Cash",
                    "ifrs_concept": "CashAndCashEquivalents",
                    "dictionary_issue": "",
                    "value": 100,
                },
                {
                    "company": "example",
                    "period": "1q2023",
                    "statement": "Income",
                    "dictionary_row": 70,
                    "financial_model_field": "Revenue",
                    "ifrs_concept": "Revenue",
                    "dictionary_issue": "",
                    "value": 500,
                },
            ]
        )

    def test_periods_sort_chronologically(self) -> None:
        periods = ["4q2022", "2q2023", "1q2023"]
        self.assertEqual(
            sorted(periods, key=period_sort_key),
            ["4q2022", "1q2023", "2q2023"],
        )

    def test_company_matching_is_case_insensitive(self) -> None:
        selected = select_company(self.frame, " Example ")
        self.assertEqual(len(selected), 3)

    def test_statement_table_has_line_items_by_period(self) -> None:
        table = statement_table(self.frame, "Balance")
        self.assertEqual(
            list(table.columns[-2:]),
            ["1q2023", "2q2023"],
        )
        self.assertEqual(table.loc[0, "1q2023"], 100)
        self.assertEqual(table.loc[0, "2q2023"], 200)


if __name__ == "__main__":
    unittest.main()
