"""Offline tests of the public creative toolkit and Workbench audit integration."""
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "modules" / "creative-toolkit"
TOOLS = MODULE / "tools"
BANK = MODULE / "taste-bank"
AUDIT = ROOT / "modules" / "creator-workflow" / "scripts" / "pptx_template_kit.py"


class CreativeToolkitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def cli(self, script, *args, code=0):
        result = subprocess.run(
            [sys.executable, "-IS", TOOLS / script, *args], cwd=self.base,
            capture_output=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return json.loads(result.stdout) if result.stdout else {}

    def test_manifest_and_stdlib(self):
        manifest = json.loads((ROOT / "tools/creative-toolkit.manifest.json").read_text("utf-8"))
        files = {e["path"]: e["sha256"] for e in manifest["files"]}
        self.assertEqual(len(files), 22)
        for relative, digest in files.items():
            self.assertEqual(hashlib.sha256((MODULE / relative).read_bytes()).hexdigest(), digest)
        for src in TOOLS.glob("*.py"):
            for node in ast.walk(ast.parse(src.read_text("utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    self.assertIn(node.module.split(".")[0], sys.stdlib_module_names)
                elif isinstance(node, ast.Import):
                    for item in node.names:
                        self.assertIn(item.name.split(".")[0], sys.stdlib_module_names)

    def test_anonymous_index_query_and_maximum(self):
        private = self.base / "sample"
        shutil.copytree(BANK / "cards", private / "cards")
        tool = "taste_flywheel.py"
        result = self.cli(tool, "--bank-dir", private, "rebuild-index")
        self.assertEqual(result["total_cards"], 12)
        self.assertEqual(json.loads((private / "index.json").read_text("utf-8")),
                         json.loads((BANK / "index.json").read_text("utf-8")))
        for tag in ([], ["--tag", "抖音"]):
            result = self.cli(tool, "query", *tag, "--limit", "9", "--format", "json")
            self.assertEqual(result["count"], 3)
            for card in result["cards"]:
                self.assertTrue(card["do_not_use_when"].strip())
                self.assertIn("匿名", card["project"])

    def test_card_writes_are_project_local_and_exclusive(self):
        tool = "taste_flywheel.py"
        card = json.loads(next((BANK / "cards").glob("*.json")).read_text("utf-8"))
        source = self.base / "card.json"
        private = self.base / "private"
        params = ["add-card", "--input", source]
        source.write_text(json.dumps(card), encoding="utf-8")
        self.cli(tool, *params, code=2)
        saved = Path(self.cli(tool, "--bank-dir", private, *params)["saved"])
        before = saved.read_bytes()
        card["after"] = "修改测试"
        source.write_text(json.dumps(card), encoding="utf-8")
        self.cli(tool, "--bank-dir", private, *params, code=2)
        self.assertEqual(saved.read_bytes(), before)
        card["do_not_use_when"] = "  "
        source.write_text(json.dumps(card), encoding="utf-8")
        self.cli(tool, "--bank-dir", private, *params, code=1)

    def test_sequence_and_soft_words(self):
        path = self.base / "sample.md"
        def check(text):
            path.write_text(text, encoding="utf-8")
            return self.cli("hygiene_lint.py", path, "--json")["total_warns"]
        pair = "先走，再看\n先听别说\n"
        self.assertEqual(check(pair + "```\n先看不问\n```"), 0)
        self.assertEqual(check(pair + "先看不问"), 1)
        self.assertEqual(check("加码 加料 蓄力 入列 诚意满满"), 5)

    def test_lint_advice_strict_mode_and_forbidden_copy(self):
        path = self.base / "稿件.md"
        tool = "hygiene_lint.py"
        self.assertFalse(self.cli(tool, self.base, "--json", code=2)["ok"])
        path.write_text("现实早睡，游戏里熬夜。圈层破壁", encoding="utf-8")
        report = self.cli(tool, path, "--json")
        self.assertGreaterEqual(report["total_warns"], 2)
        self.assertGreater(self.cli(tool, path, "--json", "--strict", code=1)["total_errors"], 0)
        path.write_text("❌ 已定稿 内部词", encoding="utf-8")
        allow = self.base / "allow.txt"
        allow.write_text("已定稿", encoding="utf-8")
        report = self.cli(tool, path, "--allow", allow, "--forbid-terms", "内部词", "--json", code=1)
        self.assertEqual(report["total_errors"], 1)

    def slide(self, name, text):
        path = self.base / name
        a = "http://schemas.openxmlformats.org/drawingml/2006/main"
        p = "http://schemas.openxmlformats.org/presentationml/2006/main"
        r = "http://schemas.openxmlformats.org/package/2006/relationships"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("ppt/slides/slide1.xml", f'<p:sld xmlns:p="{p}" xmlns:a="{a}"><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>')
            z.writestr("ppt/slides/_rels/slide1.xml.rels", f'<Relationships xmlns="{r}"><Relationship Type="r/notesSlide" Target="../notesSlides/notesSlide1.xml"/></Relationships>')
            z.writestr("ppt/notesSlides/notesSlide1.xml", f'<p:notes xmlns:p="{p}" xmlns:a="{a}"><p:sp><p:ph type="hdr"/><a:p><a:t>对标竞品</a:t></a:p></p:sp></p:notes>')
        return path

    def test_audit_respects_notes_and_project_rules(self):
        file = self.slide("a.pptx", "圈层破壁")
        out = self.base / "report.json"
        args = [AUDIT, "audit-deck", "--pptx", file, "--out", out]
        self.assertTrue(self.cli(*args)["ok"])
        self.assertEqual(json.loads(out.read_text("utf-8"))["issues"][0]["level"], "WARN")
        self.assertFalse(self.cli(*args, "--forbid-text", "破壁", code=1)["ok"])
        report = self.cli("hygiene_lint.py", file, "--pptx-audit", "--json")
        self.assertEqual(report["results"][0]["pptx_audit"]["notes_missing"], [1])
        for wording in ("对标竞品", "对标示例视觉"):
            self.slide("a.pptx", wording)
            self.assertFalse(self.cli(*args, code=1)["ok"])

    def test_distill_preserves_input_and_existing_output(self):
        before = self.slide("before.pptx", "示例活动原稿")
        after = self.slide("after.pptx", "示例活动新稿")
        orig = after.read_bytes()
        out = self.base / "diff.json"
        args = ["taste_flywheel.py", "distill-pptx-diff", "--before", before,
                "--after", after, "--project", "sample", "--out"]
        self.assertEqual(self.cli(*args, out)["candidate_cards"], 1)
        self.cli(*args, out, code=2)
        self.cli(*args, after, code=2)
        self.assertEqual(after.read_bytes(), orig)

    def test_launcher_and_both_offline_boards(self):
        tool = "render_board.py"
        target = self.base / "launcher.html"
        self.assertEqual(self.cli(tool, "launcher", "--out", target)["scenarios"], 7)
        self.assertEqual(target.read_text("utf-8"), (MODULE / "studio-launcher.html").read_text("utf-8"))
        self.assertNotRegex(target.read_text("utf-8"), r"(?i)(?:src|href)=.https?:")
        for cmd, key in (("idea-board", "ideas"), ("creator-board", "creators")):
            source = self.base / "sample.json"
            payload = {"project": "</script>", key: [{"id": "ID'1", "title": "</script>", "name": "</script>"}]}
            source.write_text(json.dumps(payload), encoding="utf-8")
            target = self.base / (key + ".html")
            extra = ["--embed-images"] if key == "creators" else []
            self.cli(tool, cmd, "--input", source, "--out", target, *extra)
            self.assertEqual(len(re.findall(r"</script>", target.read_text("utf-8"), re.I)), 1)


if __name__ == "__main__":
    unittest.main()
