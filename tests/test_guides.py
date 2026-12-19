"""The usage guide and the templates folder stay complete, valid and in step with each other."""
import re
import tempfile
import unittest
from pathlib import Path

import yaml

from etl_audit import load_suite, run_suite
from etl_audit.config import SuiteLoader, read_document
from etl_audit.dataset import load_plan
from etl_audit.qa import CHECKS
from test_examples_run import Permissive
from test_references import blocks, complete

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"
GUIDE = ROOT / "USAGE.md"


class GuideTests(unittest.TestCase):
    def test_every_template_runs(self):
        for path in sorted(TEMPLATES.glob("*.yaml")):
            if "generate" in read_document(path):
                load_plan(path)
                continue
            suite = load_suite(path)
            for label, rule in suite.checks.items():
                with self.subTest(template=path.name, check=label), tempfile.TemporaryDirectory() as tmp:
                    single = suite.model_copy(update={"checks": {label: rule}, "jobs": []})
                    run = run_suite(single, base_dir=TEMPLATES, output=tmp, adapter=Permissive(suite, rule))
                    self.assertNotEqual(run.results[0].status, "error", run.results[0].note)

    def test_every_validation_has_a_template_and_a_section(self):
        guide = GUIDE.read_text(encoding="utf-8")
        for label, (kind, _, _) in CHECKS.items():
            with self.subTest(check=label):
                path = TEMPLATES / (label.lower().replace(" ", "-") + ".yaml")
                self.assertIn(kind, {rule.kind for rule in load_suite(path).checks.values()})
                section = guide.split(f"\n#### {label}\n")[1].split("\n#### ")[0]
                self.assertIn(path.read_text(encoding="utf-8").split("\ntests:\n")[1], section)
                self.assertIn(f'etl-audit check "{label}"', section)

    def test_guide_examples_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            example = Path(tmp) / "example.yaml"
            for heading, text in blocks(GUIDE, "yaml"):
                with self.subTest(heading=heading):
                    example.write_text(yaml.safe_dump(complete(yaml.load(text, Loader=SuiteLoader)), sort_keys=False), encoding="utf-8")
                    load_suite(example)

    def test_links(self):
        for path in (GUIDE, ROOT / "README.md", ROOT / "CAPABILITIES.md", TEMPLATES / "README.md"):
            for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                if link.startswith("http"):
                    continue
                name, _, anchor = link.partition("#")
                target = path.parent / name if name else path
                with self.subTest(file=path.name, link=link):
                    self.assertTrue(target.exists())
                    if anchor:
                        headings = re.findall(r"^#+ (.+)$", target.read_text(encoding="utf-8"), re.M)
                        self.assertIn(anchor, [re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings])


if __name__ == "__main__":
    unittest.main()
