#!/usr/bin/env python3
"""
PPT Workbench - 母版侦测、原生 Speaker Notes 写入与视觉卫生审计 CLI（宿主无关）
子命令：
  1. inspect-template : 提取参考 PPTX 画布尺寸、字号/字体直方图、Notes 覆盖及母版/外框特征
  2. set-notes        : 安全写入/更新原生 Speaker Notes 到新副本，并独立重打开回读校验 100% 一致
  3. audit-deck       : 检查上屏内部参数泄漏、Notes 覆盖、非双数字号与圆角框线/序号标徽噪点
"""

import argparse
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from xml.dom import minidom

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"

PRESENTATION = "ppt/presentation.xml"
PRESENTATION_RELS = "ppt/_rels/presentation.xml.rels"


def _rel_path(part: str) -> str:
    return posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")


def _resolve_part(owner: str, target: str) -> str:
    return target.lstrip("/") if target.startswith("/") else posixpath.normpath(
        posixpath.join(posixpath.dirname(owner), target)
    )


def _notes_part(archive: zipfile.ZipFile, slide_part: str) -> Optional[str]:
    try:
        rels = ET.fromstring(archive.read(_rel_path(slide_part)))
    except KeyError:
        return None
    matches = [
        _resolve_part(slide_part, rel.attrib["Target"])
        for rel in rels
        if rel.attrib["Type"].endswith("/notesSlide") and rel.attrib.get("TargetMode") != "External"
    ]
    if len(matches) > 1:
        raise ValueError(f"一页只能绑定一个备注部件：{slide_part}")
    return matches[0] if matches else None


def _note_paragraph(paragraph: ET.Element) -> str:
    return "".join(
        node.text or "" if node.tag == f"{A_NS}t" else "\v"
        for node in paragraph.iter()
        if node.tag in {f"{A_NS}t", f"{A_NS}br"}
    )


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


def _read_slide_notes(z: zipfile.ZipFile, slide_part: str) -> str:
    part = _notes_part(z, slide_part)
    if not part:
        return ""
    root = ET.fromstring(z.read(part))
    for shape in root.iter(f"{P_NS}sp"):
        ph = shape.find(f".//{P_NS}ph")
        if ph is not None and ph.attrib.get("type") == "body":
            return "\n".join(_note_paragraph(para) for para in shape.iter(f"{A_NS}p"))
    return ""


def inspect_template(pptx_path: Path) -> Dict[str, Any]:
    with zipfile.ZipFile(pptx_path) as archive:
        size = ET.fromstring(archive.read(PRESENTATION)).find(f"{P_NS}sldSz")
        if size is None:
            raise ValueError("PPTX 缺少画布尺寸")
        width_emu, height_emu = int(size.attrib["cx"]), int(size.attrib["cy"])
    width_pt = round(width_emu / 12700.0, 2)
    height_pt = round(height_emu / 12700.0, 2)

    font_families: Counter = Counter()
    font_sizes: Counter = Counter()
    slides_summary = []
    notes_count = 0

    with zipfile.ZipFile(pptx_path) as z:
        for page_num, slide_part in _resolve_slides(z):
            root = ET.fromstring(z.read(slide_part))
            texts = []
            for para in root.iter(f"{A_NS}p"):
                t = "".join(x.text or "" for x in para.iter(f"{A_NS}t")).strip()
                if t:
                    texts.append(t)
            for tag in ("rPr", "defRPr", "endParaRPr"):
                for el in root.iter(f"{A_NS}{tag}"):
                    sz = el.attrib.get("sz")
                    if sz and sz.isdigit():
                        pt = round(int(sz) / 100.0, 1)
                        font_sizes[str(int(pt) if pt.is_integer() else pt)] += 1
                    for ftag in ("latin", "ea"):
                        fel = el.find(f"{A_NS}{ftag}")
                        if fel is not None and fel.attrib.get("typeface"):
                            font_families[fel.attrib["typeface"]] += 1

            sp_shapes = list(root.iter(f"{P_NS}sp"))
            pic_shapes = list(root.iter(f"{P_NS}pic"))
            frame_candidates = []
            for sp in sp_shapes:
                c_nv = sp.find(f".//{P_NS}cNvPr")
                sname = c_nv.attrib.get("name", "") if c_nv is not None else ""
                xfrm = sp.find(f".//{A_NS}xfrm")
                off = xfrm.find(f"{A_NS}off") if xfrm is not None else None
                ext = xfrm.find(f"{A_NS}ext") if xfrm is not None else None
                if off is not None and ext is not None:
                    w_pt = round(int(ext.attrib.get("cx", "0")) / 12700.0, 1)
                    h_pt = round(int(ext.attrib.get("cy", "0")) / 12700.0, 1)
                    if w_pt >= width_pt * 0.8:
                        frame_candidates.append({
                            "name": sname,
                            "x_pt": round(int(off.attrib.get("x", "0")) / 12700.0, 1),
                            "y_pt": round(int(off.attrib.get("y", "0")) / 12700.0, 1),
                            "w_pt": w_pt,
                            "h_pt": h_pt,
                        })

            note_txt = _read_slide_notes(z, slide_part)
            if note_txt:
                notes_count += 1

            slides_summary.append({
                "page": page_num,
                "title_preview": texts[0][:60] if texts else "",
                "shape_count": len(sp_shapes),
                "pic_count": len(pic_shapes),
                "has_notes": bool(note_txt),
                "wide_frame_elements": frame_candidates[:8],
            })

    return {
        "ok": True,
        "file": str(pptx_path),
        "slide_count": len(slides_summary),
        "canvas": {
            "width_emu": width_emu,
            "height_emu": height_emu,
            "width_pt": width_pt,
            "height_pt": height_pt,
            "ratio_wh": round(width_emu / max(1, height_emu), 4),
        },
        "font_families_top": dict(font_families.most_common(10)),
        "font_sizes_pt": dict(sorted(font_sizes.items(), key=lambda kv: float(kv[0]))),
        "notes_coverage_pct": round((notes_count / max(1, len(slides_summary))) * 100, 1),
        "slides": slides_summary,
    }


def _parse_notes_spec(raw: Any) -> Dict[int, str]:
    mapping: Dict[int, str] = {}
    if isinstance(raw, dict):
        items = raw.get("notes") if "notes" in raw else raw
        if isinstance(items, dict):
            for k, v in items.items():
                mapping[int(k)] = str(v)
        elif isinstance(items, list):
            for entry in items:
                mapping[int(entry["page"])] = str(entry["notes"])
    elif isinstance(raw, list):
        for entry in raw:
            mapping[int(entry["page"])] = str(entry["notes"])
    if not mapping:
        raise ValueError("notes JSON 未解析出任何 {page: notes} 条目")
    return mapping


def _append_xml(source: zipfile.ZipFile, candidate: zipfile.ZipFile, part: str, select) -> bytes:
    new = minidom.parseString(candidate.read(part))
    additions = [
        node for node in new.documentElement.childNodes if node.nodeType == node.ELEMENT_NODE and select(node)
    ]
    if not additions:
        raise ValueError(f"缺少新增备注所需的 XML 记录：{part}")
    try:
        original = minidom.parseString(source.read(part))
    except KeyError:
        original = minidom.parseString(new.documentElement.cloneNode(deep=False).toxml())
    destination = original.documentElement
    for node in additions:
        added = original.importNode(node, deep=True)
        # Retain namespace declarations inherited from the generated root.
        for attr in new.documentElement.attributes.values():
            if attr.name == "xmlns" or attr.prefix == "xmlns":
                added.setAttribute(attr.name, attr.value)
        following = None
        if node.localName == "notesMasterIdLst":
            following = next(
                (child for child in destination.childNodes
                 if child.nodeType == child.ELEMENT_NODE and child.localName not in {"sldMasterIdLst"}),
                None,
            )
        destination.insertBefore(added, following)
    return original.toxml(encoding="UTF-8")


def _copy_notes_only(source: zipfile.ZipFile, candidate: zipfile.ZipFile, slides: list[str], out: Path) -> None:
    updates = {}
    new_parts = set()
    source_names = set(source.namelist())
    master_needed = False
    for slide in slides:
        prior = _notes_part(source, slide)
        current = _notes_part(candidate, slide)
        if not current or not current.startswith("ppt/notesSlides/") or (prior and prior != current):
            raise ValueError(f"生成的备注与原稿页关系不一致：{slide}")
        if current in updates or (not prior and current in source_names):
            raise ValueError(f"备注部件与其他页面冲突：{current}")
        updates[current] = candidate.read(current)
        if prior:
            continue
        rel_path = _rel_path(slide)
        updates[rel_path] = _append_xml(
            source, candidate, rel_path,
            lambda node: node.getAttribute("Type").endswith("/notesSlide"),
        )
        note_rels = _rel_path(current)
        updates[note_rels] = candidate.read(note_rels)
        new_parts.add(current)
        for rel in ET.fromstring(updates[note_rels]):
            if rel.attrib["Type"].endswith("/notesMaster"):
                master = _resolve_part(current, rel.attrib["Target"])
                if master in source_names:
                    continue
                if not master.startswith("ppt/notesMasters/"):
                    raise ValueError("备注母版路径不符合 PPTX 结构")
                master_needed = True
                master_rels = _rel_path(master)
                updates[master] = candidate.read(master)
                updates[master_rels] = candidate.read(master_rels)
                new_parts.add(master)
                for resource in ET.fromstring(updates[master_rels]):
                    target = _resolve_part(master, resource.attrib["Target"])
                    if target not in source_names:
                        if not target.startswith("ppt/notesMasters/"):
                            raise ValueError("新增备注母版引用超出预期范围")
                        updates[target] = candidate.read(target)
                        new_parts.add(target)
    if master_needed:
        updates[PRESENTATION_RELS] = _append_xml(
            source, candidate, PRESENTATION_RELS,
            lambda node: node.getAttribute("Type").endswith("/notesMaster"),
        )
        updates[PRESENTATION] = _append_xml(
            source, candidate, PRESENTATION, lambda node: node.localName == "notesMasterIdLst",
        )
    if new_parts:
        updates["[Content_Types].xml"] = _append_xml(
            source, candidate, "[Content_Types].xml",
            lambda node: node.getAttribute("PartName").lstrip("/") in new_parts,
        )
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as result:
        for info in source.infolist():
            data = updates.pop(info.filename) if info.filename in updates else source.read(info)
            result.writestr(info, data)
        for part, data in updates.items():
            result.writestr(part, data)


def _officecli_path() -> str:
    settings = Path(__file__).resolve().parents[3] / "workflow-tools.json"
    if settings.is_file():
        return json.loads(settings.read_text(encoding="utf-8-sig"))["officecli"]
    return "officecli"


def set_notes(in_pptx: Path, notes_map: Dict[int, str], out_pptx: Path, officecli: Optional[str] = None) -> Dict[str, Any]:
    if out_pptx.exists() or in_pptx.resolve() == out_pptx.resolve():
        raise FileExistsError("请指定尚不存在的新 PPTX 路径")
    out_pptx.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(in_pptx) as source, tempfile.TemporaryDirectory(dir=out_pptx.parent) as directory:
        slides = dict(_resolve_slides(source))
        if not notes_map or not notes_map.keys() <= slides.keys():
            raise ValueError(f"请提供有效页码，原稿共 {len(slides)} 页")
        staged = Path(directory, "staged.pptx")
        shutil.copyfile(in_pptx, staged)
        commands = [
            {"command": "set", "path": f"/slide[{page}]", "props": {"notes": text}}
            for page, text in sorted(notes_map.items())
        ]
        spec = Path(directory, "batch.json")
        spec.write_text(json.dumps(commands, ensure_ascii=False), encoding="utf-8")
        result = subprocess.run(
            [officecli or _officecli_path(), "batch", str(staged), "--input", str(spec), "--json"],
            capture_output=True, encoding="utf-8", timeout=180, check=True,
            env={**os.environ, "OFFICECLI_SKIP_UPDATE": "1", "OFFICECLI_NO_AUTO_INSTALL": "1", "OFFICECLI_NO_AUTO_RESIDENT": "1", "OFFICECLI_RESIDENT_FLUSH": "each"},
        )
        report = json.loads(result.stdout)
        if not report.get("success") or report.get("data", {}).get("summary", {}).get("succeeded") != len(commands):
            raise ValueError("OfficeCLI 未完整写入指定备注")
        final = Path(directory, "verified.pptx")
        with zipfile.ZipFile(staged) as edited:
            _copy_notes_only(source, edited, [slides[page] for page in notes_map], final)
        with zipfile.ZipFile(final) as verify:
            if verify.testzip() is not None:
                raise ValueError("备注副本 ZIP 校验失败")
            for page, expected in notes_map.items():
                if _read_slide_notes(verify, slides[page]) != expected:
                    raise ValueError(f"第 {page} 页的原生备注回读有差异")
        os.link(final, out_pptx)
    return {
        "ok": True,
        "in_pptx": str(in_pptx),
        "out_pptx": str(out_pptx),
        "total_slides": len(slides),
        "written_pages": sorted(notes_map),
        "mismatches": [],
    }


# Project-specific prohibitions stay independent of these default copy checks.
LEAK_PATTERNS = [
    ("ERROR", "内部制作参数或对标词上屏", r"对标(?:竞品|[\u4e00-\u9fff]{2,6}(?:视觉|风格|画风))|极细(?:纯白)?宋体|冷调慢放|青灰冷调"),
    ("WARN", "上屏出现公关夸大黑话（建议删减或改写为平实人话）", r"圈层破壁|声量破圈|层层引爆|大头部|顶级.{0,6}时刻"),
]


def audit_deck(pptx_path: Path, forbidden_text: tuple[str, ...] = ()) -> Dict[str, Any]:
    issues: List[Dict[str, Any]] = []
    font_counter: Counter = Counter()
    notes_missing: List[int] = []
    notes_covered: List[int] = []
    high_box_pages: List[Dict[str, Any]] = []
    badge_pages: List[int] = []

    with zipfile.ZipFile(pptx_path) as z:
        slides = _resolve_slides(z)
        for page_num, slide_part in slides:
            root = ET.fromstring(z.read(slide_part))
            for para in root.iter(f"{A_NS}p"):
                txt = "".join(x.text or "" for x in para.iter(f"{A_NS}t")).strip()
                if not txt:
                    continue
                for level, message, pattern in LEAK_PATTERNS:
                    if re.search(pattern, txt):
                        issues.append({"level": level, "page": page_num, "message": message})
                for term in forbidden_text:
                    if term.strip() and term.casefold() in txt.casefold():
                        issues.append({"level": "ERROR", "page": page_num, "message": f"命中本项目禁上屏文字：{term}"})

            for tag in ("rPr", "defRPr", "endParaRPr"):
                for el in root.iter(f"{A_NS}{tag}"):
                    sz = el.attrib.get("sz")
                    if sz and sz.isdigit():
                        pt = round(int(sz) / 100.0, 1)
                        font_counter[str(int(pt) if pt.is_integer() else pt)] += 1

            box_count = 0
            has_num_badge = False
            for sp in root.iter(f"{P_NS}sp"):
                prst = sp.find(f".//{A_NS}prstGeom")
                geom = prst.attrib.get("prst", "") if prst is not None else ""
                if geom in {"roundRect", "rect"}:
                    box_count += 1
                sp_txt = "".join(x.text or "" for x in sp.iter(f"{A_NS}t")).strip()
                if geom == "ellipse" and sp_txt in {"1", "2", "3", "01", "02", "03"}:
                    has_num_badge = True
            if box_count > 12:
                high_box_pages.append({"page": page_num, "box_count": box_count})
            if has_num_badge:
                badge_pages.append(page_num)

            if _read_slide_notes(z, slide_part):
                notes_covered.append(page_num)
            else:
                notes_missing.append(page_num)

    odd_sizes = [
        k for k in font_counter
        if (not float(k).is_integer() or int(float(k)) % 2 != 0)
    ]
    total = len(slides)
    return {
        "ok": not any(i["level"] == "ERROR" for i in issues),
        "file": str(pptx_path),
        "slide_count": total,
        "notes_coverage_pct": round((len(notes_covered) / max(1, total)) * 100, 1),
        "notes_covered": notes_covered,
        "notes_missing": notes_missing,
        "font_sizes_pt": dict(sorted(font_counter.items(), key=lambda kv: float(kv[0]))),
        "odd_or_fractional_font_sizes_pt": sorted(odd_sizes, key=float),
        "high_box_density_pages": high_box_pages,
        "numeric_circle_badge_pages": badge_pages,
        "issues": issues,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="PPT Workbench - 母版侦测、原生备注写入与视觉审计 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect-template", help="提取参考 PPTX 母版与字号规格")
    p_ins.add_argument("--pptx", required=True)
    p_ins.add_argument("--out", required=True)

    p_notes = sub.add_parser("set-notes", help="写入原生 Speaker Notes 到新 PPTX 副本并校验回读")
    p_notes.add_argument("--pptx", required=True)
    p_notes.add_argument("--notes-json", required=True)
    p_notes.add_argument("--out", required=True)
    p_notes.add_argument("--officecli", help="默认使用托管的 OfficeCLI，独立调用也可指定此路径")

    p_aud = sub.add_parser("audit-deck", help="审计 PPTX 上屏泄漏、Notes 覆盖、字号与噪点")
    p_aud.add_argument("--pptx", required=True)
    p_aud.add_argument("--out", required=True)
    p_aud.add_argument("--forbid-text", action="append", default=[], help="此项目禁止上屏的文字，可重复指定")

    args = parser.parse_args()
    if args.cmd == "inspect-template":
        res = inspect_template(Path(args.pptx))
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "out": args.out, "slide_count": res["slide_count"], "canvas": res["canvas"]}, ensure_ascii=False, indent=2))
    elif args.cmd == "set-notes":
        raw_notes = json.loads(Path(args.notes_json).read_text(encoding="utf-8-sig"))
        notes_map = _parse_notes_spec(raw_notes)
        res = set_notes(Path(args.pptx), notes_map, Path(args.out), args.officecli)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    elif args.cmd == "audit-deck":
        res = audit_deck(Path(args.pptx), tuple(args.forbid_text))
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"ok": res["ok"], "out": args.out, "slide_count": res["slide_count"], "notes_coverage_pct": res["notes_coverage_pct"], "issue_count": len(res["issues"])}, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
