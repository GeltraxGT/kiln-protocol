import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Scaffold(unittest.TestCase):
    def test_contract_and_readme_exist(self):
        self.assertTrue((ROOT / "CONTRACT.md").is_file())
        self.assertIn("Kiln Protocol", (ROOT / "README.md").read_text())


if __name__ == "__main__":
    unittest.main()
