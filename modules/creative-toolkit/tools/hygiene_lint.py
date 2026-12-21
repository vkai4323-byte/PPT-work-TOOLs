#!/usr/bin/env python3
"""
Creative Toolkit v2 - L1 职业卫生与事实底线自动化体检脚本（纯标准库，宿主无关）
用法:
    python hygiene_lint.py <文件或目录路径> [--strict] [--allow <白名单文件>] [--forbid-terms <词或文件>] [--pptx-audit] [--json]
"""

import argparse
import json
import posixpath
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# 1. 高危 AI 四字伪黑话 / 公关空话 (WARN；--strict 升为 ERROR)
AI_CLICHES = [
    "未曝先透", "同频定调", "长尾深挖", "双轨翻译", "坐标贴靠",
    "触达放大", "转化收口", "声量矩阵", "心智占领", "全链路赋能",
    "全链路导流", "拉好感", "玩法教育", "零买通", "同频共振",
    "蓄水", "全力冲刺", "定制拆解", "每一步都算数",
]

# 高频悬浮套话 (WARN；--strict 升为 ERROR)
SOFT_CLICHES = [
    "加码", "加料", "蓄力", "入列", "诚意满满",
    "引爆", "拉满", "赋能", "抓手", "闭环", "破圈层", "非国内自嗨",
    "大头部", "圈层破壁", "声量破圈", "层层引爆",
]

# 2. 内部口水话 / 会议批注或执行参数误升格上屏 (ERROR)
META_LEAKS = [
    "怎么回扣目标", "配套小点", "围着它转", "大 Case", "大case",
    "安心点愿望单", "看爽点", "只做这一件事", "前策把框架搭好了",
    "我们负责让它被全网看见", "拟邀请", "（待补）", "（虚写预埋）",
    "暂按内部单价测算",
]

INTERNAL_PARAM_PATTERNS: List[Tuple[str, str, str]] = [
    ("ERROR", "核对 CPM 是否为允许公开的指标", r"(?:拉低|压低|视频|直播|整体)?\s*CPM\s*[<>≤≥]?\s*\d*|\bCPM\b"),
    ("ERROR", "内部制作参数/对标竞品词直接上屏（如“对标某竞品视觉/冷调慢放/极细宋体”）", r"对标(?:竞品|[\u4e00-\u9fff]{2,6}(?:视觉|风格|画风))|极细(?:纯白)?宋体|冷调慢放|青灰冷调"),
    ("ERROR", "内部执行标签/流程词直接上屏（如“跟拍模板/声量破圈抓手”）", r"跟拍模板|声量破圈抓手"),
    ("ERROR", "AI 否定约束回声上屏（如“不要做成…/不要鸡汤”）", r"不要做成|不要鸡汤|不要竞品感"),
    ("WARN", "内部预算协同口径疑似上屏（如“内部直邀口径不占执行预算”，请核对披露权限）", r"(?:内部|资源)?直邀.*不占.*预算|不占供应商预算"),
]

# 会议举例词误当策略标题预警 (WARN)
MEETING_EXAMPLE_WORDS = [
    "包机酒", "关键动作", "社交讨论参考",
]

# 3. 公式化排比 / AI 味标点 / 冗余引述 (REGEX)
FORMULA_PATTERNS: List[Tuple[str, str, str]] = [
    ("ERROR", "不仅…更要/还要…AI说教公式句式", r"不仅[^。\n]{1,25}(?:更要|还要)[^。\n]{1,30}(?:最后|最终)?"),
    ("WARN", "不仅…而且…（若为大字策略情绪推进可保留，若在内容卡里则打散）", r"不仅[^。\n]{1,25}而且[^。\n]{1,30}"),
    ("ERROR", "既是…也是…说教句式", r"既是[^。\n]{1,20}(?:也是|又是)[^。\n]{1,20}"),
    ("ERROR", "01让人信/02让人想玩/03让人改观公式标签", r"0[1-3]\s*让人(?:信|想玩|改观|记住)"),
    ("WARN", "疑似硬凑三段论动作(三件事/四个步骤)", r"(?:第[一二三四]件事|三件事|三个动作|四步法)"),
    ("WARN", "AI 味标点拼接（同时堆砌间隔号 · 与竖线 ｜）", r"·[^。\n]{1,30}｜|｜[^。\n]{1,30}·"),
    ("WARN", "AI 味间隔号 · 高频堆砌（单行出现 >=2 个 ·）", r"·[^。\n]{1,35}·"),
    ("WARN", "冗余代表作播放量引述（直接写过往风格与本期动作即可）", r"(?:代表作|贴合)[^。\n]{0,12}《[^》\n]+》[^。\n]{0,12}\d+\s*[wW万亿]?\s*(?:播放|赞)"),
    ("WARN", "检测到「整点/玩点/吃点」常规动词句式，请确认确属巧思", r"#[^#\n]{0,10}(?:整点|玩点|吃点)[^#\n]{1,12}#"),
    ("WARN", "命中虚高套话搭配「做高…」→ 建议替换为具体画面或业务结果", r"做高(?:数据|声量|热度|意愿|留存|流水|期望|愿望单)"),
    ("WARN", "话题疑似过长的内容陈述句（>10字常缺悬念与网感）", r"#[\u4e00-\u9fffA-Za-z0-9]{11,}#"),
    ("ERROR", "鸡汤式 AI 广告金句「…算数」", r"(?:才|都|这一[命步天场把局回次])[,，]?\s*算数"),
    ("ERROR", "乙方自造塑料栏目名词病（《…联防局/定责室/护送赛/红黑榜/保卫战/大赏》等）", r"《[^》\n]{2,26}(?:联防局|定责室|护送赛|红黑榜|保卫战|大赏|通行证|保命签|诊疗所|研究院|观察室|情报局|鉴赏室|全记录)》"),
    ("WARN", "疑似傻直前后对比句式（建议直接写具体动作，不要直白喊“现实A、游戏B”）", r"现实[^。\n]{1,14}[，,、vsVS/]+[^。\n]{0,8}(?:游戏里|游戏内|星上|线上|局内)|嘴上说[^。\n]{1,10}[，,][^。\n]{0,8}身体"),
]

# 4. HTML 幻灯片版式/方言隐患
HTML_PATTERNS: List[Tuple[str, str, str]] = [
    ("ERROR", "HTML 禁区：存在 <style> 标签", r"<style[\s>]"),
    ("ERROR", "HTML 禁区：存在 !important 补丁", r"!important"),
    ("WARN", "HTML 疑似包含 <table>（请核实是否为推导页禁区）", r"<table[\s>]"),
]

TEXT_EXTS = {".md", ".html", ".htm", ".txt"}
A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P_NS = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def check_html_font_sizes(text: str, is_deck: bool) -> List[Tuple[str, int, str]]:
    issues: List[Tuple[str, int, str]] = []
    min_px = 20.0 if is_deck else 12.0
    label = "HTML deck 20px" if is_deck else "1280px 网页提案 12px"
    for line_no, line in enumerate(text.splitlines(), start=1):
        for m in re.finditer(r"font-size\s*:\s*(\d+(?:\.\d+)?)\s*px", line, re.IGNORECASE):
            val = float(m.group(1))
            if val < min_px:
                issues.append((
                    "ERROR",
                    line_no,
                    f"HTML 字号 {val:g}px 低于 {label} 安全下限 (片段: {line.strip()[:80]})",
                ))
    return issues


def check_cjk_spacing(line: str) -> bool:
    if any(k in line for k in ("http://", "https://", "style=", "class=", "<", ">", "```", "──")):
        return False
    return bool(re.search(r"[\u4e00-\u9fff][A-Za-z0-9]|[A-Za-z0-9][\u4e00-\u9fff]", line))


def _resolve_pptx_slides(z: zipfile.ZipFile) -> List[Tuple[int, str]]:
    """按 ppt/presentation.xml 真实顺序返回 [(1-based page_num, 'ppt/slides/slideX.xml'), ...]。"""
    names = set(z.namelist())
    pres_path = "ppt/presentation.xml"
    rels_path = "ppt/_rels/presentation.xml.rels"
    if pres_path in names and rels_path in names:
        try:
            pres_root = ET.fromstring(z.read(pres_path))
            rels_root = ET.fromstring(z.read(rels_path))
            rid_to_target: Dict[str, str] = {}
            for rel in rels_root.findall(f"{REL_NS}Relationship"):
                rid = rel.attrib.get("Id", "")
                target = rel.attrib.get("Target", "")
                if target:
                    norm = posixpath.normpath(posixpath.join("ppt", target.lstrip("/")))
                    if target.startswith("/"):
                        norm = target.lstrip("/")
                    rid_to_target[rid] = norm
            ordered: List[Tuple[int, str]] = []
            for idx, sld_id in enumerate(pres_root.iter(f"{P_NS}sldId"), start=1):
                rid = sld_id.attrib.get(f"{R_NS}id", "")
                target = rid_to_target.get(rid)
                if target and target in names:
                    ordered.append((idx, target))
            if ordered:
                return ordered
        except ET.ParseError:
            pass

    slide_re = re.compile(r"ppt/slides/slide(\d+)\.xml")
    fallback = []
    for n in names:
        m = slide_re.fullmatch(n)
        if m:
            fallback.append((int(m.group(1)), n))
    fallback.sort(key=lambda x: x[0])
    return [(i, n) for i, (_, n) in enumerate(fallback, start=1)]


def _get_slide_notes_path(z: zipfile.ZipFile, slide_part: str) -> Optional[str]:
    names = set(z.namelist())
    rels_part = posixpath.join(posixpath.dirname(slide_part), "_rels", posixpath.basename(slide_part) + ".rels")
    if rels_part not in names:
        return None
    try:
        rels_root = ET.fromstring(z.read(rels_part))
        for rel in rels_root.findall(f"{REL_NS}Relationship"):
            rtype = rel.attrib.get("Type", "")
            if rtype.endswith("/notesSlide"):
                target = rel.attrib.get("Target", "")
                if not target:
                    continue
                norm = target.lstrip("/") if target.startswith("/") else posixpath.normpath(
                    posixpath.join(posixpath.dirname(slide_part), target)
                )
                if norm in names:
                    return norm
    except ET.ParseError:
        return None
    return None


def extract_pptx_text_and_audit(path: Path) -> Tuple[str, Dict[str, Any]]:
    """仅提取幻灯片上屏文字（不混入 Speaker Notes），并计算 PPTX 结构卫生指标。"""
    lines_out: List[str] = []
    font_counter: Counter = Counter()
    notes_covered: List[int] = []
    notes_missing: List[int] = []
    high_box_pages: List[Dict[str, Any]] = []
    numeric_badge_pages: List[int] = []
    bracket_hits = 0

    with zipfile.ZipFile(path) as z:
        slides = _resolve_pptx_slides(z)
        for page_num, slide_part in slides:
            lines_out.append(f"[P{page_num}]")
            root = ET.fromstring(z.read(slide_part))

            # 上屏文本只来自 slideX.xml
            for para in root.iter(f"{A_NS}p"):
                line = "".join(t.text or "" for t in para.iter(f"{A_NS}t")).strip()
                if line:
                    lines_out.append(line)
                    bracket_hits += len(re.findall(r"【[^】\n]+】", line))

            # 字号直方图
            for tag in ("rPr", "defRPr", "endParaRPr"):
                for el in root.iter(f"{A_NS}{tag}"):
                    sz = el.attrib.get("sz")
                    if sz and sz.isdigit():
                        pt = round(int(sz) / 100.0, 1)
                        font_counter[str(int(pt) if pt.is_integer() else pt)] += 1

            # 形状噪点统计（圆角矩形/普通矩形数量、1/2/3独立数字标号）
            box_count = 0
            has_num_badge = False
            for sp in root.iter(f"{P_NS}sp"):
                prst = sp.find(f".//{A_NS}prstGeom")
                geom = prst.attrib.get("prst", "") if prst is not None else ""
                if geom in {"roundRect", "rect"}:
                    box_count += 1
                sp_text = "".join(t.text or "" for t in sp.iter(f"{A_NS}t")).strip()
                if geom == "ellipse" and sp_text in {"1", "2", "3", "01", "02", "03"}:
                    has_num_badge = True
            if box_count > 12:
                high_box_pages.append({"page": page_num, "rect_and_roundRect_count": box_count})
            if has_num_badge:
                numeric_badge_pages.append(page_num)

            # Speaker Notes 覆盖检查
            notes_part = _get_slide_notes_path(z, slide_part)
            has_note_text = False
            if notes_part:
                nroot = ET.fromstring(z.read(notes_part))
                note_texts = []
                for sp in nroot.iter(f"{P_NS}sp"):
                    ph = sp.find(f".//{P_NS}ph")
                    if ph is None or ph.attrib.get("type") != "body":
                        continue
                    txt = "".join(t.text or "" for t in sp.iter(f"{A_NS}t")).strip()
                    if txt:
                        note_texts.append(txt)
                if any(t for t in note_texts):
                    has_note_text = True
            if has_note_text:
                notes_covered.append(page_num)
            else:
                notes_missing.append(page_num)

    total_slides = len(slides)
    odd_sizes = []
    for k in font_counter:
        try:
            v = float(k)
            if not v.is_integer() or int(v) % 2 != 0:
                odd_sizes.append(k)
        except ValueError:
            pass

    audit = {
        "slide_count": total_slides,
        "notes_covered": notes_covered,
        "notes_missing": notes_missing,
        "notes_coverage_pct": round((len(notes_covered) / total_slides) * 100, 1) if total_slides else 0.0,
        "font_sizes_pt": dict(sorted(font_counter.items(), key=lambda kv: float(kv[0]))),
        "distinct_font_size_count": len(font_counter),
        "odd_or_fractional_font_sizes_pt": sorted(odd_sizes, key=float),
        "high_box_density_pages": high_box_pages,
        "numeric_circle_badge_pages": numeric_badge_pages,
        "bracket_tag_count": bracket_hits,
    }
    return "\n".join(lines_out), audit


def load_forbid_terms(spec: Optional[str]) -> List[str]:
    if not spec:
        return []
    p = Path(spec)
    if p.exists() and p.is_file():
        return [
            ln.strip()
            for ln in p.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
    return [t.strip() for t in re.split(r"[,，\n]+", spec) if t.strip()]


def lint_file(
    path: Path,
    strict: bool = False,
    allow: Optional[List[str]] = None,
    forbid_terms: Optional[List[str]] = None,
    pptx_audit: bool = False,
) -> Dict[str, Any]:
    allow = allow or []
    forbid_terms = forbid_terms or []
    skip_stats = {"allow": 0, "marker": 0}
    audit_data: Optional[Dict[str, Any]] = None

    if path.suffix.lower() == ".pptx":
        text, audit_data = extract_pptx_text_and_audit(path)
    else:
        text = path.read_text(encoding="utf-8", errors="replace")

    lines = text.splitlines()
    issues: List[Dict[str, Any]] = []
    is_html = path.suffix.lower() in {".html", ".htm"}

    def add_issue(level: str, line_no: int, message: str) -> None:
        issues.append({"level": level, "line": line_no, "message": message})

    repeated_lines = []
    sequence = re.compile(r"先[一-鿿]{1,6}[，,、\s]*(?:再|不|别)")
    markdown = path.suffix.lower() == ".md"
    in_code_block = False
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if markdown and stripped.startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue

        # Project prohibitions still apply to approved wording and visible labels.
        for term in forbid_terms:
            if term.casefold() in line.casefold():
                add_issue("ERROR", idx, f"命中本项目专属禁用词「{term}」: {stripped[:70]}")

        if allow and any(a in line for a in allow):
            skip_stats["allow"] += 1
            continue

        if markdown and (stripped.startswith("<!--") or stripped.startswith("- **❌") or stripped.startswith("| `")):
            skip_stats["marker"] += 1
            continue

        if sequence.search(line):
            repeated_lines.append(idx)

        for kw in AI_CLICHES:
            if kw in line:
                add_issue("ERROR" if strict else "WARN", idx, f"命中高危 AI 伪黑话/空话「{kw}」 → 改用实在动作与具体业务表达")

        for kw in META_LEAKS:
            if kw in line:
                add_issue("ERROR", idx, f"命中内部口水话/元信息回声「{kw}」 → 禁止直接上屏")

        for level, desc, pattern in INTERNAL_PARAM_PATTERNS:
            if re.search(pattern, line, re.IGNORECASE):
                add_issue(level, idx, f"{desc}: {stripped[:70]}")

        for kw in MEETING_EXAMPLE_WORDS:
            if kw in line:
                add_issue("WARN", idx, f"疑似会议举例词或冗余小标「{kw}」 → 核实是否应精简删除")

        for kw in SOFT_CLICHES:
            if kw in line:
                level = "ERROR" if strict else "WARN"
                add_issue(level, idx, f"命中浮夸套话「{kw}」 → 建议替换为具体画面或动作结果")

        for level, desc, pattern in FORMULA_PATTERNS:
            if re.search(pattern, line):
                add_issue(level if strict else "WARN", idx, f"{desc}: {stripped[:70]}")

        if strict and check_cjk_spacing(line):
            add_issue("INFO", idx, f"疑似缺少中西文/数字空格: {stripped[:70]}")

    if len(repeated_lines) >= 3:
        add_issue("WARN", repeated_lines[0], f"有 {len(repeated_lines)} 行重复使用先…再/不/别，请结合语境复核备选句式")

    if is_html:
        is_deck = ("1280px" not in text) and (("<section" in text.lower()) or ("1920px" in text) or ("data-ppt-id" in text))
        if is_deck:
            for level, desc, pattern in HTML_PATTERNS:
                for idx, line in enumerate(lines, start=1):
                    if re.search(pattern, line, re.IGNORECASE):
                        add_issue(level, idx, desc)
        elif "!important" in text:
            for idx, line in enumerate(lines, start=1):
                if "!important" in line:
                    add_issue("WARN", idx, "HTML 存在 !important 补丁，建议收敛字号层级")
        for level, lno, msg in check_html_font_sizes(text, is_deck):
            add_issue(level, lno, msg)

    if pptx_audit and audit_data is not None:
        if audit_data["notes_missing"]:
            add_issue(
                "WARN",
                0,
                f"PPTX Speaker Notes 覆盖率 {audit_data['notes_coverage_pct']}%，缺备注页: {audit_data['notes_missing']}",
            )
        if audit_data["odd_or_fractional_font_sizes_pt"]:
            add_issue(
                "INFO",
                0,
                f"检测到非双数/小数字号(pt): {audit_data['odd_or_fractional_font_sizes_pt']}（建议对齐同层级双数字号）",
            )
        if audit_data["high_box_density_pages"]:
            add_issue(
                "WARN",
                0,
                f"高矩形框线密度预警（>12个/页，疑似过度框线噪点）: {audit_data['high_box_density_pages']}",
            )
        if audit_data["numeric_circle_badge_pages"]:
            add_issue(
                "WARN",
                0,
                f"检测到圆形序号标徽(1/2/3)页: {audit_data['numeric_circle_badge_pages']}",
            )
        if audit_data["bracket_tag_count"] > 0:
            add_issue(
                "INFO",
                0,
                f"检测到【】方括号标签 {audit_data['bracket_tag_count']} 处，建议清理为自然排版",
            )

    return {
        "file": str(path),
        "issues": issues,
        "skip_stats": skip_stats,
        "pptx_audit": audit_data if pptx_audit else None,
    }


def collect_files(target: Path) -> List[Path]:
    if target.is_file():
        return [target] if target.suffix.lower() in TEXT_EXTS | {".pptx"} else []
    exts = TEXT_EXTS | {".pptx"}
    return sorted(p for p in target.rglob("*") if p.is_file() and p.suffix.lower() in exts)


def main() -> int:
    parser = argparse.ArgumentParser(description="Creative Toolkit v2 - L1 职业卫生与事实底线体检脚本")
    parser.add_argument("target", help="待检查的文件或目录路径")
    parser.add_argument("--strict", action="store_true", help="开启严格模式（浮夸词升为 ERROR）")
    parser.add_argument("--allow", help="白名单文件（每行一个子串，# 开头为注释）")
    parser.add_argument("--forbid-terms", help="L3 项目专属禁用词（逗号分隔或 UTF-8 文件路径）")
    parser.add_argument("--pptx-audit", action="store_true", help="对 PPTX 额外输出 Notes 覆盖、字号与噪点审计")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出全部体检结果")
    args = parser.parse_args()

    allow: List[str] = []
    if args.allow:
        allow_path = Path(args.allow)
        if not allow_path.exists():
            print(f"[ERROR] 白名单文件不存在: {allow_path}", file=sys.stderr)
            return 2
        allow = [l.strip() for l in allow_path.read_text(encoding="utf-8").splitlines() if l.strip() and not l.strip().startswith("#")]

    forbid_terms = load_forbid_terms(args.forbid_terms)

    target = Path(args.target)
    if not target.exists():
        print(f"[ERROR] 路径不存在: {target}", file=sys.stderr)
        return 2

    files = collect_files(target)
    if not files:
        if args.json:
            print(json.dumps({"ok": False, "files_scanned": 0, "results": []}, ensure_ascii=False, indent=2))
        else:
            print(f"[WARN] 未找到可检查文件 (.md/.html/.txt/.pptx): {target}")
        return 2

    results = []
    total_errors = 0
    total_warns = 0
    total_infos = 0
    total_skip_allow = 0
    total_skip_marker = 0

    for f in files:
        res = lint_file(
            f,
            strict=args.strict,
            allow=allow,
            forbid_terms=forbid_terms,
            pptx_audit=args.pptx_audit,
        )
        results.append(res)
        total_skip_allow += res["skip_stats"]["allow"]
        total_skip_marker += res["skip_stats"]["marker"]
        for item in res["issues"]:
            if item["level"] == "ERROR":
                total_errors += 1
            elif item["level"] == "WARN":
                total_warns += 1
            elif item["level"] == "INFO":
                total_infos += 1

    if args.json:
        payload = {
            "ok": total_errors == 0,
            "files_scanned": len(files),
            "total_errors": total_errors,
            "total_warns": total_warns,
            "total_infos": total_infos,
            "skip_stats": {"allow": total_skip_allow, "marker": total_skip_marker},
            "results": results,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for res in results:
            if not res["issues"] and not res["pptx_audit"]:
                continue
            print(f"\n=== {res['file']} ===")
            for item in res["issues"]:
                loc = f"L{item['line']}" if item["line"] > 0 else "AUDIT"
                print(f"  [{item['level']}] {loc}: {item['message']}")
            if res["pptx_audit"]:
                pa = res["pptx_audit"]
                print(
                    f"  [PPTX-SUMMARY] 页数={pa['slide_count']} | Notes覆盖={pa['notes_coverage_pct']}% "
                    f"| 字号种类={pa['distinct_font_size_count']} | 缺失Notes页={pa['notes_missing']}"
                )
        print(f"\n体检完成：共扫描 {len(files)} 个文件，ERROR={total_errors}，WARN={total_warns}，INFO={total_infos}")
        print(f"跳过统计：白名单 {total_skip_allow} 行，标记跳过 {total_skip_marker} 行")

    return 1 if total_errors > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
