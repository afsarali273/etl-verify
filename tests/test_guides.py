"""The usage guide and the templates folder stay complete, valid and in step with each other."""
import re
import shlex
import tempfile
import unittest
from pathlib import Path

import yaml

from etl_verify import load_suite, run_suite
from etl_verify.cli import parser
from etl_verify.config import SuiteLoader, read_document
from etl_verify.dataset import load_plan
from etl_verify.qa import CHECKS
from test_examples_run import Permissive, rule_columns, write_snapshot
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
                    tables = {alias: table.model_copy(update={"snapshot": str(Path(tmp) / table.snapshot)}) if table.snapshot else table
                              for alias, table in suite.tables.items()}
                    for table in tables.values():
                        if table.snapshot:
                            write_snapshot(table.snapshot, rule_columns(rule))
                    single = suite.model_copy(update={"checks": {label: rule}, "jobs": [], "tables": tables})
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
                self.assertIn(f'etl-verify check "{label}"', section)

    def test_guide_examples_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            example = Path(tmp) / "example.yaml"
            for path in (GUIDE, ROOT / "README.md"):
                for heading, text in blocks(path, "yaml"):
                    with self.subTest(file=path.name, heading=heading):
                        document = complete(yaml.load(text, Loader=SuiteLoader))
                        example.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
                        load_plan(example) if "generate" in document else load_suite(example)

    def test_readme_commands_parse_and_name_every_validation(self):
        shown = set()
        for path in (ROOT / "README.md", ROOT / "CONTRIBUTING.md"):
            for _, text in blocks(path, "console"):
                for line in text.splitlines():
                    if line.startswith("etl-verify ") and not line.endswith("--help"):
                        with self.subTest(file=path.name, line=line):
                            args = parser().parse_args(shlex.split(line)[1:])
                            shown.add(getattr(args, "test", None))
        self.assertLessEqual(set(CHECKS), shown)

    def test_links(self):
        for path in (GUIDE, TEMPLATES / "README.md", ROOT / "docs/reference.md",
                     *(ROOT / name for name in ("README.md", "CAPABILITIES.md", "CONTRIBUTING.md"))):
            for link in re.findall(r"""\]\(([^)]+)\)|(?:src|href)="([^"]+)\"""", path.read_text(encoding="utf-8")):
                link = "".join(link)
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
