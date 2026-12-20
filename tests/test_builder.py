"""The builder page in builder/: it is up to date, covers every check, and reads YAML as the tool does."""
import importlib.util
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

from etl_verify.config import COUNTS_ROWS, SuiteLoader
from etl_verify.qa import CHECKS, METADATA

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "builder"


def load_build():
    spec = importlib.util.spec_from_file_location("builder_build", BUILDER / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Parses each text with yaml.js, then writes the result back out with it.
NODE_SCRIPT = """
const Y = require(process.argv[1]);
let input = "";
process.stdin.on("data", d => input += d).on("end", () => {
  const out = JSON.parse(input).map(text => {
    try { const value = Y.parse(text); return {value, dumped: Y.dump(value)}; }
    catch (e) { return {error: e.message}; }
  });
  process.stdout.write(JSON.stringify(out));
});
"""


class BuilderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = load_build()

    def test_page_is_up_to_date(self):
        result = subprocess.run([sys.executable, str(BUILDER / "build.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_every_check_and_setting_is_in_the_page(self):
        checks = {item["label"]: item for item in self.build.catalogue()}
        self.assertEqual(set(checks), set(CHECKS))
        classes = self.build.rule_classes()
        for label, (kind, _, _) in CHECKS.items():
            with self.subTest(check=label):
                item = checks[label]
                self.assertEqual(item["kind"], kind)
                settings = {field["name"] for field in item["fields"]}
                own = set(classes[kind].model_fields) - {"kind", "name"}
                # The tool refuses these settings on this check, so the page leaves them out.
                if kind not in COUNTS_ROWS:
                    own.discard("max_percent")
                if kind in METADATA or not {"source", "target", "table"} & own:
                    own.discard("inputs")
                self.assertEqual(own - settings, set(), "settings missing from the builder")
                for field in item["fields"]:
                    self.assertTrue(field["help"], f"{field['name']} has no help")
                    self.assertTrue(field["widget"], f"{field['name']} has no control")

    def test_every_template_is_in_the_page(self):
        files = {item["file"] for item in self.build.templates()}
        self.assertEqual(files, {path.name for path in (ROOT / "templates").iterdir() if path.suffix in {".yaml", ".yml", ".json"}})

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_page_reads_yaml_as_the_tool_does(self):
        texts = [item["text"] for item in self.build.templates() if not item["file"].endswith(".json")]
        for topic in self.build.examples():
            for section in [{"items": topic["intro"]}, *topic["sections"]]:
                texts += [item["text"] for item in section["items"] if item["type"] == "code" and item["lang"] in {"yaml", "yml"}]
        self.assertGreater(len(texts), 200)
        result = subprocess.run(["node", "-e", NODE_SCRIPT, str(BUILDER / "src" / "yaml.js")], input=json.dumps(texts),
                                capture_output=True, text=True, check=True)
        for text, parsed in zip(texts, json.loads(result.stdout)):
            with self.subTest(text=text[:80]):
                expected = yaml.load(text, Loader=SuiteLoader)
                self.assertNotIn("error", parsed, parsed.get("error"))
                self.assertEqual(parsed["value"], expected)
                self.assertEqual(yaml.load(parsed["dumped"], Loader=SuiteLoader), expected)


if __name__ == "__main__":
    unittest.main()
