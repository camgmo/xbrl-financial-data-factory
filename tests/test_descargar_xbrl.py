from pathlib import Path
import tempfile
import unittest

from descargar_xbrl import load_config


class DescargarXbrlConfigTest(unittest.TestCase):
    def test_load_config_accepts_utf8_bom(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            config_path.write_text(
                (
                    '\ufeff{"salida":".","trabajos":[{'
                    '"codigo_entidad":"21",'
                    '"tipo_entidad":"39",'
                    '"desde":"1q2025",'
                    '"hasta":"1q2025",'
                    '"alcance":"consolidado",'
                    '"nombre_archivo":"enka.xbrl"'
                    "}]}"
                ),
                encoding="utf-8",
            )

            output_dir, jobs = load_config(config_path)

            self.assertEqual(output_dir, Path("."))
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0].entity_code, "21")
            self.assertEqual(jobs[0].output_name, "enka.xbrl")


if __name__ == "__main__":
    unittest.main()
