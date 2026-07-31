from pathlib import Path
import tempfile
import unittest

from run_pipeline import load_companies


class RunPipelineTest(unittest.TestCase):
    def test_load_companies_accepts_utf8_bom_config(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            config_path.write_text(
                '\ufeff{"trabajos":[{"nombre_archivo":"Enka.xbrl"}]}',
                encoding="utf-8",
            )

            self.assertEqual(load_companies(config_path), ["enka"])


if __name__ == "__main__":
    unittest.main()
