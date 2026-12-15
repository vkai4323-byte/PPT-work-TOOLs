import os
import shutil
import subprocess
import zipfile
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

OFFICECLI = os.getenv("WORKBENCH_TEST_OFFICECLI") or shutil.which("officecli")

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "modules" / "creator-workflow" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import cover_compose  # noqa: E402
import creator_qualify  # noqa: E402
import pptx_template_kit  # noqa: E402


class TestUpgradeTools(unittest.TestCase):
    def test_creator_qualify_filters_low_reach_and_bans(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            img_p = td_p / "ok.png"
            Image.new("RGB", (64, 64), (120, 40, 40)).save(img_p)

            payload = {
                "project": "测试项目",
                "thresholds": {"min_likes": 500, "viral_likes": 3000, "min_views": 5000, "viral_views": 50000, "min_fans": 10000},
                "banned_creators": ["测试排除账号"],
                "other_phase_creators": ["发酵期已定"],
                "creators": [
                    {
                        "exact_id": "1234567890123456789",
                        "name": "合格达人",
                        "platform": "douyin",
                        "fans": 200000,
                        "views": 120000,
                        "content_type": "实况嘴硬",
                        "creator_type": "游戏头部",
                        "commercial_status": "confirmed_paid",
                        "commercial_evidence": "测试夹具：对应作品的合作披露",
                        "avatar_path": str(img_p),
                        "cover_path": str(img_p),
                    },
                    {
                        "exact_id": "2234567890123456789",
                        "name": "低播路人",
                        "platform": "douyin",
                        "fans": 5000,
                        "views": 800,
                        "content_type": "攻略",
                        "creator_type": "素人",
                    },
                    {
                        "exact_id": "3234567890123456789",
                        "name": "测试排除账号",
                        "platform": "bilibili",
                        "fans": 500000,
                        "views": 300000,
                        "content_type": "实况",
                        "creator_type": "垂类",
                    },
                    {
                        "exact_id": "4234567890123456789",
                        "name": "缺分类达人",
                        "platform": "bilibili",
                        "fans": 150000,
                        "views": 80000,
                        "content_type": "",
                        "creator_type": "",
                    },
                ],
            }
            res = creator_qualify.qualify_records(payload)
            by_name = {c["name"]: c for c in res["creators"]}
            self.assertEqual(by_name["合格达人"]["qualification_status"], "qualified_marketing")
            self.assertEqual(by_name["低播路人"]["qualification_status"], "rejected_low_reach")
            self.assertEqual(by_name["测试排除账号"]["qualification_status"], "rejected")
            self.assertEqual(by_name["缺分类达人"]["qualification_status"], "review_required")

            board_path = td_p / "board.html"
            creator_qualify.render_standalone_board(res, board_path, embed_images=True)
            html_txt = board_path.read_text(encoding="utf-8")
            self.assertIn("data:image/jpeg;base64,", html_txt)
            self.assertNotIn("https://", html_txt)

    def test_cover_compose_viral_and_dialogue_without_rembg(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            bg = td_p / "bg.jpg"
            cut = td_p / "cut.png"
            Image.new("RGB", (640, 360), (40, 60, 90)).save(bg)
            foreground = Image.new("RGBA", (200, 300))
            foreground.paste((200, 80, 80, 255), (10, 10, 190, 300))
            foreground.save(cut)

            out_viral = td_p / "viral.png"
            meta1 = cover_compose.compose(
                {
                    "mode": "viral_cover",
                    "width": 1280,
                    "height": 720,
                    "background": {"path": str(bg)},
                    "cutout": {"path": str(cut), "auto_cutout": False, "white_outline": True},
                    "title_lines": [{"text": "测试大花字标题", "color": "#FFDA44", "size": 60}],
                },
                out_override=str(out_viral),
            )
            self.assertTrue(out_viral.exists())
            self.assertEqual(meta1["aspect_ratio"], "16:9")
            self.assertEqual(meta1["asset_kind"], "local_composite_concept")
            self.assertTrue(Path(meta1["meta_file"]).exists())

            out_dial = td_p / "dial.png"
            meta2 = cover_compose.compose(
                {
                    "mode": "dialogue_slice",
                    "width": 1280,
                    "height": 720,
                    "background": {"path": str(bg)},
                    "subtitles": [{"text": "以为学会了假死，就能骗过所有人。", "style": "cinematic_bottom"}],
                },
                out_override=str(out_dial),
            )
            self.assertTrue(out_dial.exists())
            self.assertEqual(meta2["width"], 1280)
            self.assertEqual(meta2["height"], 720)

    @unittest.skipUnless(OFFICECLI, "需要 OfficeCLI 测试写入原生备注")
    def test_pptx_template_kit_inspect_notes_and_audit(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            in_pptx = td_p / "in.pptx"
            out_pptx = td_p / "out.pptx"

            env = {**os.environ, "OFFICECLI_SKIP_UPDATE": "1", "OFFICECLI_NO_AUTO_INSTALL": "1", "OFFICECLI_NO_AUTO_RESIDENT": "1"}
            for command in (
                ["create", str(in_pptx)],
                ["add", str(in_pptx), "/", "--type", "slide"],
                ["add", str(in_pptx), "/", "--type", "slide"],
                ["add", str(in_pptx), "/slide[1]", "--type", "shape", "--prop", "text=标题：CPM 60"],
            ):
                subprocess.run([OFFICECLI, *command], env=env, capture_output=True, check=True)
            baseline = in_pptx.read_bytes()

            spec = pptx_template_kit.inspect_template(in_pptx)
            self.assertEqual(spec["slide_count"], 2)
            self.assertEqual(spec["notes_coverage_pct"], 0.0)

            note = "这是仅给演讲者看的内部备注。\n第二行：保留两个空格  "
            notes_res = pptx_template_kit.set_notes(in_pptx, {1: note}, out_pptx, OFFICECLI)
            self.assertEqual(in_pptx.read_bytes(), baseline)
            with zipfile.ZipFile(in_pptx) as before, zipfile.ZipFile(out_pptx) as after:
                for name in before.namelist():
                    if name not in {"[Content_Types].xml", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels", "ppt/slides/_rels/slide1.xml.rels"}:
                        self.assertEqual(before.read(name), after.read(name), name)
                self.assertEqual(pptx_template_kit._read_slide_notes(after, "ppt/slides/slide1.xml"), note)
                self.assertFalse(pptx_template_kit._read_slide_notes(after, "ppt/slides/slide2.xml"))
            with self.assertRaises(FileExistsError):
                pptx_template_kit.set_notes(in_pptx, {1: "禁止覆写"}, out_pptx, OFFICECLI)
            self.assertTrue(notes_res["ok"])
            self.assertEqual(notes_res["written_pages"], [1])

            self.assertTrue(pptx_template_kit.audit_deck(out_pptx)["ok"])
            audit = pptx_template_kit.audit_deck(out_pptx, ("CPM",))
            self.assertFalse(audit["ok"])
            self.assertEqual(audit["notes_coverage_pct"], 50.0)
            self.assertTrue(any("CPM" in i["message"] for i in audit["issues"]))

    def test_creator_qualify_slot_mode_and_csv_md_export(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            payload = {
                "project": "虚拟主播图位替换",
                "slot_id": "VUP-3",
                "slot_requirements": {
                    "required_platform": "bilibili",
                    "required_niche_keywords": ["游戏", "联机"],
                    "excluded_niche_keywords": ["唱歌", "影视"],
                },
                "creators": [
                    {
                        "exact_id": "100001",
                        "name": "测试主播A",
                        "platform": "bilibili",
                        "fans": 1300000,
                        "views": 180000,
                        "content_type": "游戏实况VUP",
                        "creator_type": "B站虚拟主播",
                        "niche_evidence": "长期直播联机及多人游戏实况",
                        "commercial_status": "confirmed_paid",
                        "proposed_hook": "多人联机挑战",
                    },
                    {
                        "exact_id": "100002",
                        "name": "唱歌向VUP示例",
                        "platform": "bilibili",
                        "fans": 800000,
                        "views": 120000,
                        "content_type": "唱歌翻唱",
                        "creator_type": "B站虚拟主播",
                        "niche_evidence": "主营唱歌与音乐翻唱直播",
                        "commercial_status": "organic_unverified",
                    },
                    {
                        "exact_id": "100003",
                        "name": "抖音平台错配示例",
                        "platform": "douyin",
                        "fans": 900000,
                        "views": 200000,
                        "content_type": "游戏实况",
                        "creator_type": "抖音游戏主播",
                        "niche_evidence": "主营联机",
                    },
                ],
            }
            res = creator_qualify.qualify_records(payload)
            self.assertEqual(res["slot_id"], "VUP-3")
            by_name = {c["name"]: c for c in res["creators"]}
            self.assertEqual(by_name["测试主播A"]["slot_id"], "VUP-3")
            self.assertEqual(by_name["测试主播A"]["qualification_status"], "slot_candidate")
            self.assertEqual(by_name["唱歌向VUP示例"]["qualification_status"], "rejected")
            self.assertTrue(any("唱歌" in r for r in by_name["唱歌向VUP示例"]["reasons"]))
            self.assertEqual(by_name["抖音平台错配示例"]["qualification_status"], "rejected")

            out_csv = td_p / "slot.csv"
            out_md = td_p / "slot.md"
            creator_qualify.export_csv(res, out_csv)
            creator_qualify.export_md(res, out_md)
            csv_bytes = out_csv.read_bytes()
            self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
            csv_txt = out_csv.read_text(encoding="utf-8-sig")
            self.assertIn("VUP-3", csv_txt)
            self.assertIn("测试主播A", csv_txt)
            md_txt = out_md.read_text(encoding="utf-8")
            self.assertIn("| VUP-3 | ✅ 槽位候选 | 测试主播A |", md_txt)
            self.assertIn("唱歌向VUP示例", md_txt)

    def test_identity_and_paid_evidence_are_independent_of_engagement(self):
        specimen = {
            "platform": "douyin", "fans": 90_000, "views": 20_000,
            "content_type": "攻略", "creator_type": "游戏主播",
        }
        payload = [
            {**specimen, "exact_id": "112233", "name": "=示例", "commercial_status": "confirmed_paid"},
            {**specimen, "exact_id": 2233441234567890123, "name": "非精确 ID"},
            {**specimen, "exact_id": "https://example.invalid/1", "name": "网址冒充 ID"},
            {**specimen, "exact_id": "112234", "name": "</script><p>标题", "views": None, "likes": 100_000},
        ]
        result = creator_qualify.qualify_records(payload)
        self.assertEqual(result["summary"]["qualified_marketing"], 0)
        by_name = {record["name"]: record for record in result["creators"]}
        self.assertEqual(by_name["=示例"]["commercial_status"], "unverified")
        self.assertEqual(by_name["=示例"]["qualification_status"], "unverified_sample")
        self.assertEqual(by_name["非精确 ID"]["qualification_status"], "rejected")
        self.assertEqual(by_name["网址冒充 ID"]["qualification_status"], "rejected")
        self.assertEqual(by_name["</script><p>标题"]["qualification_status"], "review_required")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            creator_qualify.render_standalone_board(result, root / "board.html")
            creator_qualify.export_csv(result, root / "report.csv")
            board = (root / "board.html").read_text(encoding="utf-8")
            self.assertEqual(board.count("</script>"), 1)
            self.assertIn("'=示例", (root / "report.csv").read_text(encoding="utf-8-sig"))

    def test_cover_collage_and_existing_output_protected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.png"
            Image.new("RGB", (80, 80), "red").save(source)
            original = source.read_bytes()
            spec = {
                "mode": "collage_grid", "width": 400, "height": 300,
                "cards": [{"image_path": str(source), "name": "样例A"}, {"image_path": str(source), "name": "样例B"}],
            }
            with self.assertRaises(FileExistsError):
                cover_compose.compose(spec, str(source))
            self.assertEqual(source.read_bytes(), original)
            out = root / "collage.png"
            self.assertEqual(cover_compose.compose(spec, str(out))["aspect_ratio"], "4:3")
            with Image.open(out) as image:
                self.assertEqual(image.size, (400, 300))


if __name__ == "__main__":
    unittest.main()
