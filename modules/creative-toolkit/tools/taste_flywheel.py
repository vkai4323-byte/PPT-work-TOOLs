#!/usr/bin/env python3
"""
Creative Toolkit v2 - 品味飞轮 CLI（纯 Python 标准库）
功能：
  1. distill-pptx-diff : 对比两份 PPTX，自动提取人机改稿高价值 Diff 候选
  2. add-card          : 校验并存入 L3 冷存储品味卡片（强制含 do_not_use_when 边界）
  3. rebuild-index     : 重建 taste-bank/index.json
  4. query             : 按品类/调性/标签按需抽取最多 3 张卡片
"""

import argparse
import json
import posixpath
import re
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

DEFAULT_BANK_DIR = Path(__file__).resolve().parent.parent / "taste-bank"
REQUIRED_FIELDS = [
    "id",
    "project",
    "card_type",
    "genre_tags",
    "stage_tags",
    "tone_tags",
    "before",
    "after",
    "mechanism",
    "do_not_use_when",
]
VALID_CARD_TYPES = {"diff", "case", "anti_pattern"}

A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _resolve_slides(z: zipfile.ZipFile) -> List[Tuple[int, str]]:
    names = set(z.namelist())
    pres_path, rels_path = "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels"
    if pres_path in names and rels_path in names:
        try:
            pres_root = ET.fromstring(z.read(pres_path))
            rels_root = ET.fromstring(z.read(rels_path))
            rid_to_target: Dict[str, str] = {}
            for rel in rels_root.findall(f"{REL_NS}Relationship"):
                rid = rel.attrib.get("Id", "")
                target = rel.attrib.get("Target", "")
                if target:
                    norm = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("ppt", target))
                    rid_to_target[rid] = norm
            ordered = []
            for idx, sld_id in enumerate(pres_root.iter(f"{P_NS}sldId"), start=1):
                t = rid_to_target.get(sld_id.attrib.get(f"{R_NS}id", ""))
                if t and t in names:
                    ordered.append((idx, t))
            if ordered:
                return ordered
        except ET.ParseError:
            pass
    slide_re = re.compile(r"ppt/slides/slide(\d+)\.xml")
    found = sorted(
        ((int(m.group(1)), n) for n in names if (m := slide_re.fullmatch(n))),
        key=lambda x: x[0],
    )
    return [(i, n) for i, (_, n) in enumerate(found, start=1)]


def _extract_slide_summaries(pptx_path: Path) -> List[Dict[str, Any]]:
    summaries: List[Dict[str, Any]] = []
    with zipfile.ZipFile(pptx_path) as z:
        names = set(z.namelist())
        for page_num, slide_part in _resolve_slides(z):
            root = ET.fromstring(z.read(slide_part))
            lines: List[str] = []
            for para in root.iter(f"{A_NS}p"):
                txt = "".join(t.text or "" for t in para.iter(f"{A_NS}t")).strip()
                if txt:
                    lines.append(txt)
            sp_count = len(list(root.iter(f"{P_NS}sp")))
            pic_count = len(list(root.iter(f"{P_NS}pic")))
            box_count = sum(
                1
                for pr in root.iter(f"{A_NS}prstGeom")
                if pr.attrib.get("prst") in {"roundRect", "rect"}
            )
            # 备注
            notes_text = ""
            rels_part = posixpath.join(posixpath.dirname(slide_part), "_rels", posixpath.basename(slide_part) + ".rels")
            if rels_part in names:
                try:
                    rroot = ET.fromstring(z.read(rels_part))
                    for rel in rroot.findall(f"{REL_NS}Relationship"):
                        if rel.attrib.get("Type", "").endswith("/notesSlide"):
                            t = rel.attrib.get("Target", "")
                            norm = t.lstrip("/") if t.startswith("/") else posixpath.normpath(
                                posixpath.join(posixpath.dirname(slide_part), t)
                            )
                            if norm in names:
                                nroot = ET.fromstring(z.read(norm))
                                nlines = []
                                for sp in nroot.iter(f"{P_NS}sp"):
                                    ph = sp.find(f".//{P_NS}ph")
                                    if ph is None or ph.attrib.get("type") != "body":
                                        continue
                                    nt = "".join(x.text or "" for x in sp.iter(f"{A_NS}t")).strip()
                                    if nt:
                                        nlines.append(nt)
                                notes_text = "\n".join(nlines)
                                break
                except ET.ParseError:
                    pass

            title_guess = next((ln for ln in lines if len(ln) >= 4 and not re.fullmatch(r"[A-Z]\d{2}|PART\s*\d+|\d+", ln)), lines[0] if lines else "")
            summaries.append(
                {
                    "page": page_num,
                    "title_guess": title_guess[:80],
                    "lines": lines,
                    "shape_count": sp_count,
                    "pic_count": pic_count,
                    "box_count": box_count,
                    "notes_len": len(notes_text),
                }
            )
    return summaries


def _token_set(lines: List[str]) -> set:
    joined = " ".join(lines)
    # 拆成2字滑窗+英文词，适配中文无空格匹配
    words = set(re.findall(r"[A-Za-z0-9_@]+", joined.lower()))
    cjk = re.sub(r"[^\u4e00-\u9fff]", "", joined)
    for i in range(max(0, len(cjk) - 1)):
        words.add(cjk[i : i + 2])
    return words


def cmd_distill_pptx_diff(args: argparse.Namespace) -> int:
    before_path = Path(args.before)
    after_path = Path(args.after)
    if not before_path.exists() or not after_path.exists():
        print("[ERROR] 输入 PPTX 不存在", file=sys.stderr)
        return 2

    before_slides = _extract_slide_summaries(before_path)
    after_slides = _extract_slide_summaries(after_path)

    before_tokens = [_token_set(s["lines"]) for s in before_slides]
    after_tokens = [_token_set(s["lines"]) for s in after_slides]

    # 对齐每一页 after 到最相似的 before 页
    page_diffs = []
    reordered_pages = []
    candidate_cards = []

    for ai, asld in enumerate(after_slides):
        atoks = after_tokens[ai]
        best_bi = None
        best_sim = -1.0
        for bi, btoks in enumerate(before_tokens):
            union = len(atoks | btoks)
            sim = (len(atoks & btoks) / union) if union else 0.0
            if sim > best_sim:
                best_sim = sim
                best_bi = bi

        matched_before = before_slides[best_bi] if (best_bi is not None and best_sim >= 0.18) else None
        if matched_before is None and ai < len(before_slides):
            matched_before = before_slides[ai]
            match_mode = "by_position_fallback"
        else:
            match_mode = "by_similarity"

        if matched_before:
            if matched_before["page"] != asld["page"] and match_mode == "by_similarity" and best_sim >= 0.35:
                reordered_pages.append(
                    {
                        "before_page": matched_before["page"],
                        "after_page": asld["page"],
                        "similarity": round(best_sim, 3),
                        "title_after": asld["title_guess"],
                    }
                )
            b_set = set(matched_before["lines"])
            a_set = set(asld["lines"])
            removed = [ln for ln in matched_before["lines"] if ln not in a_set]
            added = [ln for ln in asld["lines"] if ln not in b_set]
            shape_delta = asld["shape_count"] - matched_before["shape_count"]
            box_delta = asld["box_count"] - matched_before["box_count"]
            pic_delta = asld["pic_count"] - matched_before["pic_count"]
            notes_delta = asld["notes_len"] - matched_before["notes_len"]

            diff_entry = {
                "after_page": asld["page"],
                "before_page": matched_before["page"],
                "match_mode": match_mode,
                "similarity": round(best_sim, 3),
                "before_title": matched_before["title_guess"],
                "after_title": asld["title_guess"],
                "removed_lines": removed[:20],
                "added_lines": added[:20],
                "shape_delta": shape_delta,
                "box_delta": box_delta,
                "pic_delta": pic_delta,
                "notes_len_delta": notes_delta,
            }
            page_diffs.append(diff_entry)

            # 自动挑出高信号改动生成候选卡草稿
            if len(removed) >= 2 or box_delta <= -2 or (removed and added):
                candidate_cards.append(
                    {
                        "id": f"{args.project}-p{asld['page']:02d}-diff-draft",
                        "project": args.project,
                        "card_type": "diff",
                        "genre_tags": ["待标注品类"],
                        "stage_tags": [f"P{asld['page']}"],
                        "tone_tags": ["人机改稿Diff"],
                        "before": " / ".join(removed[:5]) or matched_before["title_guess"],
                        "after": " / ".join(added[:5]) or asld["title_guess"],
                        "mechanism": f"形状变化 {shape_delta:+d}，框线变化 {box_delta:+d}，图数变化 {pic_delta:+d}，备注字数变化 {notes_delta:+d}（待人工补写核心原因）",
                        "do_not_use_when": "待人工补充：在何种项目/风格下不要照抄此改法",
                    }
                )

    report = {
        "project": args.project,
        "before_file": str(before_path),
        "after_file": str(after_path),
        "before_slide_count": len(before_slides),
        "after_slide_count": len(after_slides),
        "reordered_pages": reordered_pages,
        "page_diffs": page_diffs,
        "candidate_cards": candidate_cards[:6],
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.suffix.lower() != ".json" or out_path.exists():
        print("[ERROR] 请指定尚不存在的 JSON 文件，保留原稿及已有报告。", file=sys.stderr)
        return 2
    with out_path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"ok": True, "out": str(out_path), "reordered_count": len(reordered_pages), "candidate_cards": len(report["candidate_cards"])}, ensure_ascii=False, indent=2))
    return 0


def validate_card(card: Dict[str, Any]) -> List[str]:
    errs = []
    if not isinstance(card, dict):
        return ["卡片必须为 JSON 对象"]
    for k in REQUIRED_FIELDS:
        val = card.get(k)
        if k.endswith("_tags"):
            if not isinstance(val, list) or not val or not all(isinstance(t, str) and t.strip() for t in val):
                errs.append(f"{k} 必须为非空字符串数组")
        elif not isinstance(val, str) or not val.strip():
            errs.append(f"缺少有效文字: {k}")
        elif k in {"mechanism", "do_not_use_when"} and "待人工" in val:
            errs.append(f"请复核草稿并补齐 {k}")
    if str(card.get("card_type")) not in VALID_CARD_TYPES:
        errs.append(f"card_type 必须属于 {sorted(VALID_CARD_TYPES)}")
    return errs


def rebuild_index(bank_dir: Path) -> Dict[str, Any]:
    cards_dir = bank_dir / "cards"
    cards_dir.mkdir(parents=True, exist_ok=True)
    items = []
    for p in sorted(cards_dir.glob("*.json")):
        data = json.loads(p.read_text(encoding="utf-8"))
        items.append(
            {
                "id": data["id"],
                "file": f"cards/{p.name}",
                "project": data["project"],
                "card_type": data["card_type"],
                "genre_tags": data.get("genre_tags", []),
                "stage_tags": data.get("stage_tags", []),
                "tone_tags": data.get("tone_tags", []),
                "summary": str(data.get("mechanism", ""))[:100],
            }
        )
    idx = {
        "version": 1,
        "total_cards": len(items),
        "cards": items,
    }
    (bank_dir / "index.json").write_text(json.dumps(idx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return idx


def cmd_add_card(args: argparse.Namespace) -> int:
    bank_dir = Path(args.bank_dir).resolve()
    if bank_dir.is_relative_to(DEFAULT_BANK_DIR.parent) or (bank_dir / "cards").resolve().is_relative_to(DEFAULT_BANK_DIR.parent):
        print("[ERROR] 新卡必须使用 --bank-dir 指定模块外的项目私库。", file=sys.stderr)
        return 2
    in_path = Path(args.input)
    if not in_path.exists():
        print(f"[ERROR] 输入文件不存在: {in_path}", file=sys.stderr)
        return 2
    card = json.loads(in_path.read_text(encoding="utf-8-sig"))
    errs = validate_card(card)
    if errs:
        print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    safe_id = re.sub(r"[^A-Za-z0-9_\-\u4e00-\u9fff]+", "-", card["id"]).strip("-")
    cards_dir = bank_dir / "cards"
    cards_dir.mkdir(parents=True, exist_ok=True)
    dest = cards_dir / f"{safe_id}.json"
    if not safe_id or dest.exists():
        print("[ERROR] 无效或重复的卡片 ID，已有卡片保留。", file=sys.stderr)
        return 2
    with dest.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(card, ensure_ascii=False, indent=2) + "\n")
    idx = rebuild_index(bank_dir)
    print(json.dumps({"ok": True, "saved": str(dest), "total_cards": idx["total_cards"]}, ensure_ascii=False, indent=2))
    return 0


def cmd_rebuild_index(args: argparse.Namespace) -> int:
    idx = rebuild_index(Path(args.bank_dir))
    print(json.dumps({"ok": True, "total_cards": idx["total_cards"]}, ensure_ascii=False, indent=2))
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    bank_dir = Path(args.bank_dir)
    cards_dir = bank_dir / "cards"
    if not cards_dir.exists():
        print("[ERROR] taste-bank/cards 不存在", file=sys.stderr)
        return 2

    terms = []
    for raw in (args.genre, args.tone, args.tag):
        if raw:
            terms.extend([t.strip().lower() for t in re.split(r"[,，\s]+", raw) if t.strip()])

    scored: List[Tuple[int, Dict[str, Any]]] = []
    for p in sorted(cards_dir.glob("*.json")):
        c = json.loads(p.read_text(encoding="utf-8"))
        if args.type and c.get("card_type") != args.type:
            continue
        blob = " ".join(
            [
                c.get("id", ""),
                c.get("project", ""),
                c.get("mechanism", ""),
                c.get("before", ""),
                c.get("after", ""),
                " ".join(c.get("genre_tags", [])),
                " ".join(c.get("stage_tags", [])),
                " ".join(c.get("tone_tags", [])),
            ]
        ).lower()
        tag_pool = [t.lower() for t in (c.get("genre_tags", []) + c.get("stage_tags", []) + c.get("tone_tags", []))]

        score = 0
        if not terms:
            score = 1
        else:
            for term in terms:
                if any(term == tp or term in tp for tp in tag_pool):
                    score += 3
                elif term in blob:
                    score += 1
        if score > 0:
            scored.append((score, c))

    scored.sort(key=lambda x: (-x[0], x[1]["id"]))
    limit = max(1, min(args.limit, 3))
    picked = [c for _, c in scored[:limit]]

    if args.format == "json":
        print(json.dumps({"count": len(picked), "limit": limit, "cards": picked}, ensure_ascii=False, indent=2))
    else:
        print(f"### 召回 L3 冷存储参考卡（{len(picked)}/{limit} 张，默认不进全局规则）\n")
        for c in picked:
            print(f"- **[{c['card_type']}] {c['id']}**（出处：`{c['project']}`）")
            print(f"  - 标签：{', '.join(c.get('genre_tags', []))} | {', '.join(c.get('tone_tags', []))}")
            print(f"  - 改前：{c['before']}")
            print(f"  - 改后：{c['after']}")
            print(f"  - 机制：{c['mechanism']}")
            print(f"  - ⚠️ 禁用边界（do_not_use_when）：{c['do_not_use_when']}\n")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Creative Toolkit v2 - 品味飞轮 CLI")
    parser.add_argument("--bank-dir", default=str(DEFAULT_BANK_DIR), help="taste-bank 目录路径")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_diff = sub.add_parser("distill-pptx-diff", help="对比两份 PPTX，提取人机改稿 Diff 候选")
    p_diff.add_argument("--before", required=True)
    p_diff.add_argument("--after", required=True)
    p_diff.add_argument("--project", required=True)
    p_diff.add_argument("--out", required=True)
    p_diff.set_defaults(func=cmd_distill_pptx_diff)

    p_add = sub.add_parser("add-card", help="校验并写入一条品味卡片")
    p_add.add_argument("--input", required=True)
    p_add.set_defaults(func=cmd_add_card)

    p_idx = sub.add_parser("rebuild-index", help="重建 taste-bank/index.json")
    p_idx.set_defaults(func=cmd_rebuild_index)

    p_q = sub.add_parser("query", help="按标签按需抽卡（最多 3 张）")
    p_q.add_argument("--genre", default="")
    p_q.add_argument("--tone", default="")
    p_q.add_argument("--tag", default="")
    p_q.add_argument("--type", choices=sorted(VALID_CARD_TYPES), default="")
    p_q.add_argument("--limit", type=int, default=3)
    p_q.add_argument("--format", choices=["md", "json"], default="md")
    p_q.set_defaults(func=cmd_query)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
