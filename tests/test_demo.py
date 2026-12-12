import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


class DemoFiles(unittest.TestCase):
    def test_files_exist(self):
        for name in ("index.html", "kiln.js", "favicon.svg"):
            self.assertTrue((WEB / name).is_file(), name)
        self.assertTrue((ROOT / "index.html").is_file())

    def test_root_redirects_to_web(self):
        self.assertIn("web/", (ROOT / "index.html").read_text())

    def test_no_external_resources(self):
        for name in ("index.html", "kiln.js"):
            text = (WEB / name).read_text()
            # No fetched external resources: no http(s) URLs, no
            # protocol-relative URLs, no CDN/import references.
            self.assertNotRegex(text, r"https?://", name)
            self.assertNotRegex(text, r"""(?:src|href)\s*=\s*["']//""", name)
            self.assertNotIn("@import", text, name)
            self.assertNotRegex(text, r"url\(\s*['\"]?https?:", name)
        # Local assets only.
        html = (WEB / "index.html").read_text()
        self.assertIn('src="kiln.js"', html)
        self.assertIn('href="favicon.svg"', html)

    def test_honest_simulation_label(self):
        html = (WEB / "index.html").read_text().lower()
        self.assertIn("simulation", html)
        self.assertIn("invented constants", html)
        self.assertIn("not measured kiln data", html)
        self.assertIn("bench numbers are authoritative", html)

    def test_selectors_and_bands(self):
        html = (WEB / "index.html").read_text()
        for value in ("careful", "standard", "rush",
                      "uniform", "mixed", "wet", "thick"):
            self.assertIn(f'value="{value}"', html, value)
        self.assertIn("<canvas", html)
        js = (WEB / "kiln.js").read_text()
        self.assertIn("steam band", js)
        self.assertIn("quartz band", js)
        self.assertIn("500", js)
        self.assertIn("650", js)

    def test_outcomes_in_words_not_colour_alone(self):
        html = (WEB / "index.html").read_text()
        for word in ("Good", "Cracked", "Under-fired", "Over-fired"):
            self.assertIn(word, html, word)
        js = (WEB / "kiln.js").read_text()
        for word in ("Cracked", "Under-fired", "Over-fired", "Good"):
            self.assertIn(word, js, word)

    def test_counters_and_comparison(self):
        html = (WEB / "index.html").read_text()
        for element_id in ("c-good", "c-cracked", "c-quality",
                           "c-throughput", "comparison"):
            self.assertIn(f'id="{element_id}"', html, element_id)
        self.assertIn("Batch vs continuous",
                      (WEB / "kiln.js").read_text())

    def test_loading_keyboard_and_reduced_motion(self):
        html = (WEB / "index.html").read_text()
        self.assertIn('id="loading"', html)
        self.assertIn("Loading", html)
        # Native selects/buttons are keyboard operable; canvas focusable.
        self.assertIn("<select", html)
        self.assertIn("<button", html)
        self.assertIn('tabindex="0"', html)
        self.assertIn("prefers-reduced-motion", html)
        js = (WEB / "kiln.js").read_text()
        self.assertIn("prefers-reduced-motion", js)
        self.assertIn("aria-label", js)

    def test_js_mirrors_core_rules(self):
        js = (WEB / "kiln.js").read_text()
        for token in ("heatWorkCone", "maxRampBetween", "steamRisk",
                      "quartzRisk", "crackRisk", "simulateContinuous",
                      "1222"):
            self.assertIn(token, js, token)
        # No network calls from the demo script.
        self.assertNotRegex(js, r"\bfetch\s*\(")
        self.assertNotIn("XMLHttpRequest", js)


if __name__ == "__main__":
    unittest.main()
