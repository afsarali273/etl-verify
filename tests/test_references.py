import re
import shlex
import tempfile
import unittest
from pathlib import Path

from etl_verify.cli import ASSETS, parser
from etl_verify.config import SuiteLoader, load_suite, read_document
from etl_verify.dataset import load_plan
from etl_verify.qa import ROLES

import yaml

SKILL = ASSETS / "etl-verify"
REFERENCES = SKILL / "references"
PROJECT_COPY = Path(__file__).resolve().parents[1] / ".claude/skills/etl-verify"


def blocks(path, language):
    text = path.read_text(encoding="utf-8")
    for match in re.finditer(rf"^```{language}\n(.*?)^```", text, re.S | re.M):
        heading = text[:match.start()].rsplit("\n## ", 1)[-1].split("\n")[0]
        yield heading, match[1]


def complete(document):
    """Add the header that a fragment leaves out."""
    if "generate" in document or {"server", "connections", "version"} & document.keys() and "name" in document:
        return document
    if "tests" in document:
        return {"name": "Example", "server": "SQLHOST", "database": "Warehouse", "source": "stage.Customer",
                "target": "dbo.DimCustomer", "key": "customer_id", **document}
    tables = {side: {"connection": "warehouse", "name": side} for side in ("source", "target")}
    connections = {"warehouse": {"server": "SQLHOST", "database": "Warehouse"}, **document.get("connections", {})}
    return {"version": 1, "name": "Example", **document, "connections": connections,
            "tables": {**tables, **document.get("tables", {})}}


class ReferenceTests(unittest.TestCase):
    def test_every_example_is_accepted(self):
        kinds, count = {}, 0
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "rules.yaml").write_text((REFERENCES / "rules.yaml").read_text(encoding="utf-8"), encoding="utf-8")
            for name in ("reconciliation.yaml", "quality.yaml"):
                (root / name).write_text("tests: [Compare row counts]", encoding="utf-8")
            for path in sorted(REFERENCES.glob("*.md")):
                for heading, text in blocks(path, "yaml"):
                    with self.subTest(file=path.name, example=heading):
                        document = complete(yaml.load(text, Loader=SuiteLoader))
                        example = root / "example.yaml"
                        example.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
                        if "generate" in document:
                            load_plan(example)
                        else:
                            kinds.setdefault(path.stem, set()).update(r.kind for r in load_suite(example).checks.values())
                        count += 1
        self.assertGreater(count, 200)
        for kind in ROLES:
            with self.subTest(kind=kind):
                self.assertIn(kind, kinds[kind.replace("_", "-")])

    def test_every_command_parses(self):
        for path in [SKILL / "SKILL.md", *REFERENCES.glob("*.md")]:
            for _, text in blocks(path, "console"):
                for line in text.splitlines():
                    with self.subTest(file=path.name, line=line):
                        parser().parse_args(shlex.split(line)[1:])

    def test_links_and_index(self):
        index = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for path in REFERENCES.iterdir():
            self.assertIn(f"(references/{path.name})", index)
        for path in [SKILL / "SKILL.md", *REFERENCES.glob("*.md")]:
            for link in re.findall(r"\]\(([^)#]+)\)", path.read_text(encoding="utf-8")):
                with self.subTest(file=path.name, link=link):
                    self.assertTrue((path.parent / link).exists())

    def test_every_library_rule_is_shown(self):
        guide = (REFERENCES / "custom-rules.md").read_text(encoding="utf-8")
        for name in read_document(REFERENCES / "rules.yaml")["templates"]:
            self.assertIn(f"- {name}", guide)

    def test_project_copy_matches(self):
        for path in SKILL.rglob("*.*"):
            copy = PROJECT_COPY / path.relative_to(SKILL)
            self.assertTrue(copy.exists() and copy.read_bytes() == path.read_bytes(),
                            f"{copy} is out of date. Run: etl-verify skill --install .claude/skills --force")


if __name__ == "__main__":
    unittest.main()
