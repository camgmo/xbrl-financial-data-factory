from pathlib import Path
import tempfile
import unittest

from extract_xbrl_facts import extract_filing


SAMPLE_XBRL = """\
<?xml version="1.0" encoding="UTF-8"?>
<xbrli:xbrl
    xmlns:xbrli="http://www.xbrl.org/2003/instance"
    xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
    xmlns:ifrs="https://xbrl.ifrs.org/taxonomy/2023-03-23/ifrs-full"
    xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <xbrli:context id="current">
    <xbrli:entity>
      <xbrli:identifier scheme="example">issuer-1</xbrli:identifier>
      <xbrli:segment>
        <xbrldi:explicitMember dimension="ifrs:SegmentsAxis">
          ifrs:TotalCompanyMember
        </xbrldi:explicitMember>
      </xbrli:segment>
    </xbrli:entity>
    <xbrli:period>
      <xbrli:instant>2023-12-31</xbrli:instant>
    </xbrli:period>
  </xbrli:context>
  <ifrs:Assets contextRef="current" unitRef="COP" decimals="-3">123000</ifrs:Assets>
  <ifrs:Disclosure contextRef="current" xml:lang="es">Texto</ifrs:Disclosure>
  <ifrs:Missing contextRef="current" xsi:nil="true"/>
</xbrli:xbrl>
"""


class ExtractXbrlFactsTest(unittest.TestCase):
    def test_extracts_normalized_facts_and_contexts(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base_dir = Path(temp_dir)
            quarter_dir = base_dir / "4q2023"
            quarter_dir.mkdir()
            filing = quarter_dir / "example.xbrl"
            filing.write_text(SAMPLE_XBRL, encoding="utf-8")

            facts, contexts = extract_filing(filing, base_dir)

        self.assertEqual(len(facts), 3)
        self.assertEqual(facts[0]["company"], "example")
        self.assertEqual(facts[0]["period"], "4q2023")
        self.assertEqual(facts[0]["concept"], "Assets")
        self.assertEqual(facts[0]["value_numeric"], "123000")
        self.assertEqual(facts[1]["xml_lang"], "es")
        self.assertTrue(facts[2]["is_nil"])

        self.assertEqual(len(contexts), 1)
        context = contexts[0]
        self.assertEqual(context["period_type"], "instant")
        self.assertEqual(context["instant"], "2023-12-31")
        self.assertEqual(context["entity_identifier"], "issuer-1")
        self.assertTrue(context["has_dimensions"])
        self.assertEqual(context["dimension_count"], 1)


if __name__ == "__main__":
    unittest.main()
