#!/usr/bin/env python3
"""
Workbench Creators - 达人 5 维核验与样本资格门禁 CLI（宿主无关）
功能：
  1. 兼容结构化达人清单 JSON 与浏览器公开召回原始 JSON（如 browser-cards.json）
  2. 5 维核验：精确ID/平台、播放/点赞样本门槛分层、content_type × creator_type 二维校验、
     禁投/跨阶段/停更/头像封面文件真实性校验、商业合作证据分离
  3. 可选直接生成离线单文件 HTML 选品看板（--render-board）
"""

import argparse
import base64
import csv
import html
import io
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


DEFAULT_THRESHOLDS = {
    "min_likes": 500,
    "viral_likes": 3000,
    "min_views": 5000,
    "viral_views": 50000,
    "min_fans": 10000,
}


def parse_cn_number(val: Any) -> Optional[int]:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return int(val) if 0 <= val < math.inf else None
    s = str(val).strip().replace(",", "").replace("+", "")
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([万wW亿])?$", s)
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2)
    if unit in ("万", "w", "W"):
        num *= 10000
    elif unit == "亿":
        num *= 100000000
    return round(num) if math.isfinite(num) else None


def parse_browser_card(card: Dict[str, Any], term: str) -> Dict[str, Any]:
    url = str(card.get("url") or "")
    text = str(card.get("text") or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    m_vid = re.search(r"/video/(\d+)", url)
    exact_id = m_vid.group(1) if m_vid else ""

    author = ""
    for ln in reversed(lines):
        if ln.startswith("@"):
            author = ln.lstrip("@").strip()
            break

    likes = None
    body_lines = []
    for ln in lines:
        if ln == "合集" or re.fullmatch(r"\d{1,2}:\d{2}", ln):
            continue
        if ln.startswith("@") or re.fullmatch(r"\d+(?:小时前|天前|周前|月前|分钟前|年前)|\d{4}-\d{2}-\d{2}", ln):
            continue
        if likes is None and re.fullmatch(r"\d+(?:\.\d+)?[万wW亿]?", ln):
            likes = parse_cn_number(ln)
            continue
        body_lines.append(ln)

    title = body_lines[0][:90] if body_lines else ""

    return {
        "exact_id": str(exact_id),
        "name": author or "未知作者",
        "platform": "douyin",
        "likes": likes,
        "likes_display": str(likes) if likes is not None else "未知",
        "reach_display": f"{likes} 赞" if likes is not None else "待核播放",
        "proposed_hook": title,
        "source_url": url,
        "commercial_status": "unverified",
        "content_type": "",
        "creator_type": "",
        "from_browser_card": True,
    }


def _verify_image_file(path_str: Optional[str]) -> Tuple[bool, str]:
    if not path_str:
        return False, "缺少本地图片路径"
    p = Path(path_str)
    if not p.exists() or not p.is_file():
        return False, f"图片文件不存在: {path_str}"
    if p.stat().st_size == 0:
        return False, f"图片为空文件: {path_str}"
    try:
        from PIL import Image
        with Image.open(p) as im:
            im.verify()
    except Exception as exc:
        return False, f"图片文件损坏: {exc}"
    return True, "ok"


def qualify_records(payload: Any) -> Dict[str, Any]:
    thresholds = dict(DEFAULT_THRESHOLDS)
    banned_set = set()
    other_phase_set = set()
    require_2d = True
    require_media = False
    project = "达人核验"
    default_slot_id = ""
    default_slot_req: Dict[str, Any] = {}
    raw_list: List[Dict[str, Any]] = []

    if isinstance(payload, list):
        # 兼容直接传入 browser-cards.json 或达人数组
        if payload and isinstance(payload[0], dict) and "cards" in payload[0]:
            for grp in payload:
                term = str(grp.get("term") or "")
                project = term or project
                for c in grp.get("cards", []):
                    raw_list.append(parse_browser_card(c, term))
        else:
            raw_list = payload
    elif isinstance(payload, dict):
        project = str(payload.get("project") or project)
        default_slot_id = str(payload.get("slot_id") or payload.get("default_slot_id") or "").strip()
        default_slot_req = dict(payload.get("slot_requirements") or {})
        thresholds.update(payload.get("thresholds") or {})
        banned_set = {str(x).strip().lower() for x in (payload.get("banned_creators") or []) if str(x).strip()}
        other_phase_set = {str(x).strip().lower() for x in (payload.get("other_phase_creators") or []) if str(x).strip()}
        require_2d = bool(payload.get("require_2d_taxonomy", True))
        require_media = bool(payload.get("require_media_files", False))
        if "browser_cards" in payload:
            for grp in payload["browser_cards"]:
                term = str(grp.get("term") or project)
                for c in grp.get("cards", []):
                    raw_list.append(parse_browser_card(c, term))
        else:
            raw_list = payload.get("creators") or payload.get("records") or []
    else:
        raise ValueError("输入 JSON 必须为列表或包含 creators/browser_cards 的对象")

    seen_keys = set()
    results: List[Dict[str, Any]] = []
    counts = {
        "total_input": len(raw_list),
        "qualified_marketing": 0,
        "high_reach_unverified": 0,
        "slot_candidate": 0,
        "unverified_sample": 0,
        "review_required": 0,
        "rejected": 0,
        "duplicates_skipped": 0,
    }

    for idx, item in enumerate(raw_list, start=1):
        rec = dict(item)
        slot_id = str(rec.get("slot_id") or default_slot_id or "").strip()
        slot_req = dict(default_slot_req)
        if isinstance(rec.get("slot_requirements"), dict):
            slot_req.update(rec["slot_requirements"])

        platform = str(rec.get("platform") or "unknown").strip().lower()
        id_value = rec.get("exact_id", rec.get("id"))
        exact_id = id_value.strip() if isinstance(id_value, str) else ""
        valid_id = bool(re.fullmatch(r"[1-9][0-9]*", exact_id))
        name = str(rec.get("name") or rec.get("author") or f"达人{idx}").strip()

        if valid_id:
            dedup_key = (slot_id, platform, exact_id)
            if dedup_key in seen_keys:
                counts["duplicates_skipped"] += 1
                continue
            seen_keys.add(dedup_key)

        reasons: List[str] = []
        hard_reject = False
        needs_review = False

        # 维度 1：平台与精确 ID
        if not valid_id or platform not in {"douyin", "bilibili"}:
            hard_reject = True
            reasons.append("缺少精确数字 ID 或平台归属，禁止仅凭昵称入表")

        # 维度 1b：按槽位（slot_requirements）补人/换人校验
        req_plat = str(slot_req.get("required_platform") or "").strip().lower()
        if req_plat and platform != req_plat:
            hard_reject = True
            reasons.append(f"槽位要求平台为 {req_plat}，当前为 {platform}（平台不符）")

        niche_blob = " ".join(
            [
                str(rec.get("niche_evidence") or ""),
                str(rec.get("creator_type") or ""),
            ]
        ).lower()
        excl_kws = [str(k).strip() for k in (slot_req.get("excluded_niche_keywords") or []) if str(k).strip()]
        for kw in excl_kws:
            if kw.lower() in niche_blob:
                hard_reject = True
                reasons.append(f"命中槽位排除垂类关键词「{kw}」（防跨赛道/错配）")

        req_kws = [str(k).strip() for k in (slot_req.get("required_niche_keywords") or []) if str(k).strip()]
        if req_kws and not any(kw.lower() in niche_blob for kw in req_kws):
            needs_review = True
            reasons.append(f"未在人设/代表作证据中命中槽位要求关键词 {req_kws}，需复核内容匹配度")

        # 维度 4a：禁投 / 跨阶段隔离 / 停更
        name_l = name.lower()
        if name_l in banned_set or exact_id.lower() in banned_set:
            hard_reject = True
            reasons.append("命中本项目禁投/排除达人名单")
        if name_l in other_phase_set or exact_id.lower() in other_phase_set:
            hard_reject = True
            reasons.append("命中其他阶段已锁定达人名单（防止抢人/撞车）")
        if str(rec.get("active_status", "active")).lower() in {"stopped", "inactive", "停更"}:
            hard_reject = True
            reasons.append("达人已停更或长期不活跃")

        # 维度 4b：真实头像与封面核验
        av_path = rec.get("avatar_path") or rec.get("verified_avatar_path")
        cov_path = rec.get("cover_path") or rec.get("representative_cover_path")
        if av_path:
            ok_av, msg_av = _verify_image_file(av_path)
            if not ok_av:
                hard_reject = True
                reasons.append(f"头像校验失败: {msg_av}")
        elif require_media:
            needs_review = True
            reasons.append("缺少已核验头像文件")

        if cov_path:
            ok_cov, msg_cov = _verify_image_file(cov_path)
            if not ok_cov:
                hard_reject = True
                reasons.append(f"代表作封面校验失败: {msg_cov}")
        elif require_media:
            needs_review = True
            reasons.append("缺少真实代表作封面文件")

        # 维度 2：样本传播资格分层
        views_n = parse_cn_number(rec.get("views"))
        likes_n = parse_cn_number(rec.get("likes"))
        fans_n = parse_cn_number(rec.get("fans"))
        evidence = str(rec.get("commercial_evidence") or "").strip()
        comm_status = str(rec.get("commercial_status") or "unverified")
        commercial_values = {"confirmed_paid", "disclosed_campaign", "confirmed_organic", "official_account"}
        if comm_status not in commercial_values or not evidence:
            if comm_status in commercial_values:
                reasons.append("所填商业状态缺少对应作品的核实依据")
            comm_status = "unverified"
        reach_rules = thresholds if not slot_id else (payload.get("thresholds", {}) if isinstance(payload, dict) else {})
        minimum = reach_rules.get("min_views", 0)
        like_minimum = reach_rules.get("min_likes", 0)
        fan_minimum = reach_rules.get("min_fans", 0)

        reach_tier = "unknown"
        if views_n is not None:
            if views_n < minimum:
                hard_reject = True
                reach_tier = "rejected_low_reach"
                reasons.append(f"播放量 {views_n} 低于门槛 {minimum}，拦截低播样本")
            elif views_n >= thresholds["viral_views"]:
                reach_tier = "high_viral"
            else:
                reach_tier = "pass"
        elif likes_n is not None:
            if likes_n < like_minimum:
                hard_reject = True
                reach_tier = "rejected_low_reach"
                reasons.append(f"点赞 {likes_n} 低于初筛门槛 {like_minimum}，拦截低热样本")
            elif likes_n >= thresholds["viral_likes"]:
                reach_tier = "high_viral"
            else:
                reach_tier = "pass"
        elif not slot_id or minimum or like_minimum:
            needs_review = True
            reasons.append("缺少播放/点赞数值，待星图或B站渠道补核")

        if views_n is None and (minimum or not slot_id) and reach_tier != "rejected_low_reach":
            needs_review = True
            reasons.append("点赞只用于初筛，播放量待核")
        if fan_minimum and (fans_n is None or fans_n < fan_minimum):
            needs_review = True
            reasons.append(f"粉丝量缺失或低于 {fan_minimum}，需复核")

        # 维度 3：内容类型 × 达人类型 二维校验
        ct = str(rec.get("content_type") or "").strip()
        crt = str(rec.get("creator_type") or "").strip()
        if require_2d and (not ct or not crt or "待" in ct or "待" in crt):
            needs_review = True
            reasons.append("缺少清晰的「内容类型 × 达人类型」二维分类，不可混为一谈")

        # 维度 5：商业合作状态提醒
        if comm_status == "unverified" and not hard_reject:
            reasons.append("当前仅有公开内容数据，商业合作状态待星图/任务记录核实")

        if hard_reject:
            q_status = "rejected_low_reach" if reach_tier == "rejected_low_reach" else "rejected"
            counts["rejected"] += 1
        else:
            if needs_review:
                q_status = "review_required"
            elif slot_id:
                q_status = "slot_candidate"
            elif comm_status in {"confirmed_paid", "disclosed_campaign"}:
                q_status = "qualified_marketing"
            elif reach_tier == "high_viral" and comm_status == "unverified":
                q_status = "high_reach_unverified"
            else:
                q_status = "unverified_sample"
            counts[q_status] += 1

        reach_display = rec.get("reach_display") or (
            f"播 {views_n}" if views_n is not None else (f"赞 {likes_n}" if likes_n is not None else "待核")
        )
        results.append(
            {
                "slot_id": slot_id,
                "exact_id": exact_id,
                "name": name,
                "platform": platform,
                "fans": fans_n,
                "fans_display": str(rec.get("fans_display") or (fans_n if fans_n is not None else "待核")),
                "views": views_n,
                "likes": likes_n,
                "reach_display": reach_display,
                "quote": rec.get("quote") or "未填",
                "content_type": ct or "待归类",
                "creator_type": crt or "待归类",
                "commercial_status": comm_status,
                "commercial_evidence": evidence,
                "qualification_status": q_status,
                "reasons": reasons,
                "niche_evidence": rec.get("niche_evidence") or "",
                "proposed_hook": rec.get("proposed_hook") or "",
                "source_url": rec.get("source_url") or "",
                "avatar_path": av_path or "",
                "cover_path": cov_path or "",
            }
        )

    # 排序：先按槽位（空槽位排后），再按核验等级与传播表现
    order_map = {"qualified_marketing": 0, "slot_candidate": 0, "high_reach_unverified": 1, "unverified_sample": 2, "review_required": 2, "rejected": 3, "rejected_low_reach": 4}
    results.sort(key=lambda r: (r["slot_id"] or "~~~", order_map.get(r["qualification_status"], 9), -(r["views"] or 0), -(r["likes"] or 0)))

    return {
        "ok": True,
        "project": project,
        "slot_id": default_slot_id,
        "thresholds": thresholds,
        "summary": counts,
        "creators": results,
    }


def export_csv(qualified: Dict[str, Any], out_csv: Path) -> None:
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    headers = [
        "slot_id", "qualification_status", "name", "platform", "exact_id",
        "content_type", "creator_type", "fans_display", "reach_display",
        "quote", "commercial_status", "commercial_evidence", "proposed_hook", "reasons", "source_url",
    ]
    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for c in qualified["creators"]:
            row = [
                c.get("slot_id", ""),
                c.get("qualification_status", ""),
                c.get("name", ""),
                c.get("platform", ""),
                c.get("exact_id", ""),
                c.get("content_type", ""),
                c.get("creator_type", ""),
                c.get("fans_display", ""),
                c.get("reach_display", ""),
                c.get("quote", ""),
                c.get("commercial_status", ""),
                c.get("commercial_evidence", ""),
                c.get("proposed_hook", ""),
                "；".join(c.get("reasons") or []),
                c.get("source_url", ""),
            ]
            writer.writerow(["'" + cell if cell.lstrip().startswith(("=", "+", "-", "@")) or cell.startswith(("\t", "\r", "\n")) else cell for cell in map(str, row)])


def export_md(qualified: Dict[str, Any], out_md: Path) -> None:
    out_md.parent.mkdir(parents=True, exist_ok=True)
    s = qualified["summary"]
    lines = [
        f"# 达人核验结果汇总 · {qualified['project']}",
        "",
        f"> 输入 {s['total_input']} 条｜合格 {s['qualified_marketing']}｜槽位候选 {s['slot_candidate']}｜高传播待核合作 {s['high_reach_unverified']}｜其他样本 {s['unverified_sample']}｜待复核 {s['review_required']}｜拦截 {s['rejected']}｜去重 {s['duplicates_skipped']}",
        "",
        "| 槽位 | 状态 | 达人 | 平台 / 精确ID | 二维分类 | 表现 / 报价 | 合作状态 | 拟议戏眼 / 拦截原因 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    icon = {
        "qualified_marketing": "✅ 合格",
        "slot_candidate": "✅ 槽位候选",
        "high_reach_unverified": "⚠️ 高传播待核合作",
        "unverified_sample": "⚠️ 其他样本",
        "review_required": "⚠️ 待复核",
        "rejected": "🚫 拦截",
        "rejected_low_reach": "🚫 低播拦截",
    }
    for c in qualified["creators"]:
        st = icon.get(c["qualification_status"], c["qualification_status"])
        slot = c.get("slot_id") or "-"
        cat = f"{c['content_type']} × {c['creator_type']}"
        perf = f"{c['reach_display']} / {c['quote']}"
        note_bits = []
        if c.get("proposed_hook"):
            note_bits.append(str(c["proposed_hook"]).replace("|", "/").replace("\n", " ")[:48])
        if c.get("reasons"):
            note_bits.append("原因：" + "；".join(c["reasons"]).replace("|", "/"))
        cells = (slot, st, c["name"], f"{c['platform']} `{c['exact_id']}`", cat, perf, c["commercial_status"])
        clean = [html.escape(str(v)).replace("|", "&#124;").replace("\n", " ").replace("\r", " ") for v in cells]
        note = "<br>".join(html.escape(v).replace("|", "&#124;").replace("\n", " ").replace("\r", " ") for v in note_bits)
        lines.append("| " + " | ".join([*clean, note]) + " |")
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _encode_img(path_str: str, max_w: int = 360) -> str:
    if not path_str:
        return ""
    p = Path(path_str)
    if not p.exists() or not p.is_file():
        return ""
    try:
        from PIL import Image
        with Image.open(p) as im:
            if im.width > max_w:
                nh = max(1, int(im.height * (max_w / im.width)))
                im = im.resize((max_w, nh), Image.LANCZOS)
            buf = io.BytesIO()
            if im.mode in ("RGBA", "LA", "P"):
                im.save(buf, format="PNG")
                mime = "image/png"
            else:
                im.convert("RGB").save(buf, format="JPEG", quality=82)
                mime = "image/jpeg"
            return f"data:{mime};base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
    except (OSError, ValueError):
        return ""


def render_standalone_board(qualified: Dict[str, Any], out_html: Path, embed_images: bool = False) -> None:
    cards = []
    for index, c in enumerate(qualified["creators"]):
        av_uri = _encode_img(c["avatar_path"], 160) if embed_images else (Path(c["avatar_path"]).resolve().as_uri() if c["avatar_path"] and Path(c["avatar_path"]).exists() else "")
        cov_uri = _encode_img(c["cover_path"], 400) if embed_images else (Path(c["cover_path"]).resolve().as_uri() if c["cover_path"] and Path(c["cover_path"]).exists() else "")
        cards.append({**c, "index": index, "avatar_uri": av_uri, "cover_uri": cov_uri})

    safe_proj = html.escape(str(qualified["project"]))
    payload_json = json.dumps(cards, ensure_ascii=False).replace("<", "\\u003c")
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>达人核验选品看板 - {safe_proj}</title>
<style>
*{{box-sizing:border-box}} body{{margin:0;font-family:"Microsoft YaHei",sans-serif;background:#f5f7fb;color:#181c25;padding-bottom:84px}}
.top{{background:#141821;color:#fff;padding:18px 24px;border-bottom:4px solid #e0243c}}
.top h1{{margin:0 0 4px;font-size:20px}} .top p{{margin:0;color:#b8c1d1;font-size:13px}}
.wrap{{max-width:1320px;margin:20px auto;padding:0 18px}}
.bar{{display:flex;flex-wrap:wrap;gap:10px;align-items:center;background:#fff;border:1px solid #e4e8f0;border-radius:12px;padding:12px;margin-bottom:16px}}
.pill{{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:600;background:#eef1f6;color:#374151}}
.ok{{background:#e8f7ef;color:#0f9d58}} .warn{{background:#fef3c7;color:#d97706}} .bad{{background:#fee2e2;color:#dc2626}} .acc{{background:#fff0f2;color:#e0243c}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:14px}}
.card{{background:#fff;border:1px solid #e4e8f0;border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:8px}}
.card.sel{{border-color:#0f9d58;box-shadow:0 6px 18px rgba(15,157,88,.12)}}
.btn{{border:1px solid #d1d5db;background:#fff;border-radius:8px;padding:7px 12px;font-size:13px;font-weight:600;cursor:pointer}}
.btn.pri{{background:#e0243c;color:#fff;border-color:#e0243c}}
.foot{{position:fixed;left:0;right:0;bottom:0;background:#141821;color:#fff;padding:12px 24px;display:flex;justify-content:space-between;align-items:center}}
.av{{width:40px;height:40px;border-radius:50%;object-fit:cover;background:#e5e7eb;display:flex;align-items:center;justify-content:center;font-weight:700}}
.cov{{width:100%;aspect-ratio:16/9;background:#eef1f6;border-radius:8px;overflow:hidden;display:flex;align-items:center;justify-content:center;font-size:12px;color:#6b7280}}
.cov img{{width:100%;height:100%;object-fit:cover}}
textarea{{width:100%;font-family:Consolas,monospace;font-size:12px}}
.modal{{display:none;position:fixed;inset:0;background:rgba(0,0,0,.55);align-items:center;justify-content:center;padding:20px;z-index:99}}
.modal.open{{display:flex}} .mbox{{background:#fff;border-radius:12px;max-width:720px;width:100%;padding:18px}}
</style>
</head>
<body>
<div class="top"><h1>达人 5 维核验选品看板 · {safe_proj}</h1><p>低播样本与缺项已自动分流标记 · 勾选入围达人后一键复制锁单清单</p></div>
<div class="wrap">
  <div class="bar">
    <select id="fst" onchange="render()"><option value="all">全部状态</option><option value="ok">✅ 合格准入</option><option value="warn">⚠️ 待复核</option><option value="bad">🚫 已拦截</option></select>
    <input id="fq" placeholder="搜索昵称 / ID / 选题..." style="padding:6px 10px;border:1px solid #d1d5db;border-radius:8px;" oninput="render()">
    <span class="pill ok">合格 <strong id="n-ok">0</strong></span>
    <span class="pill warn">待复核 <strong id="n-warn">0</strong></span>
    <span class="pill bad">已拦截 <strong id="n-bad">0</strong></span>
  </div>
  <div id="grid" class="grid"></div>
</div>
<div class="foot">
  <div>已勾选 <strong id="nsel">0</strong> 位达人</div>
  <button class="btn pri" onclick="exportSel()">复制勾选的候选（Markdown）</button>
</div>
<div id="md" class="modal"><div class="mbox"><div style="display:flex;justify-content:space-between;margin-bottom:8px;"><strong>请按 Ctrl+C 复制锁单清单</strong><button class="btn" onclick="document.getElementById('md').classList.remove('open')">关闭</button></div><textarea id="mtxt" rows="12" readonly></textarea></div></div>
<script>
const DATA={payload_json}; const SEL={{}}; DATA.forEach(d=>SEL[d.index]=false);
function grp(s){{return (s==='qualified_marketing'||s==='slot_candidate')?'ok':(s.startsWith('rejected')?'bad':'warn');}}
function esc(s){{return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}}
function render(){{
  const f=document.getElementById('fst').value, q=document.getElementById('fq').value.trim().toLowerCase();
  document.getElementById('n-ok').textContent=DATA.filter(d=>grp(d.qualification_status)==='ok').length;
  document.getElementById('n-warn').textContent=DATA.filter(d=>grp(d.qualification_status)==='warn').length;
  document.getElementById('n-bad').textContent=DATA.filter(d=>grp(d.qualification_status)==='bad').length;
  const list=DATA.filter(d=>(f==='all'||grp(d.qualification_status)===f)&&(!q||(d.name+d.exact_id+d.proposed_hook+d.content_type).toLowerCase().includes(q)));
  document.getElementById('grid').innerHTML=list.map(d=>{{
    const g=grp(d.qualification_status);
    const badge=g==='ok'?'<span class="pill ok">✅ 合格</span>':(g==='warn'?'<span class="pill warn">⚠️ 待复核</span>':'<span class="pill bad">🚫 已拦截</span>');
    return `<div class="card ${{SEL[d.index]?'sel':''}}">
      <div style="display:flex;gap:10px;align-items:center;">
        ${{d.avatar_uri?`<img class="av" src="${{d.avatar_uri}}">`:`<div class="av">${{esc(d.name.slice(0,2))}}</div>`}}
        <div style="flex:1;min-width:0;"><div style="display:flex;justify-content:space-between;gap:6px;"><strong>${{esc(d.name)}}</strong>${{badge}}</div><div style="font-size:12px;color:#6b7280;">${{esc(d.slot_id||'无槽位')}} · ${{esc(d.platform)}} · ${{esc(d.exact_id)}}</div></div>
      </div>
      <div class="cov">${{d.cover_uri?`<img src="${{d.cover_uri}}">`:'<span>暂无本地封面</span>'}}</div>
      <div><span class="pill acc">${{esc(d.content_type)}} × ${{esc(d.creator_type)}}</span> <span class="pill">${{esc(d.commercial_status)}}</span> <span class="pill">${{esc(d.reach_display)}}</span></div>
      ${{d.proposed_hook?`<div style="font-size:13px;">${{esc(d.proposed_hook)}}</div>`:''}}
      ${{(d.reasons||[]).length?`<ul style="margin:0;padding-left:18px;font-size:12px;color:#6b7280;">${{d.reasons.map(r=>`<li>${{esc(r)}}</li>`).join('')}}</ul>`:''}}
      <label style="font-size:13px;font-weight:600;margin-top:auto;"><input type="checkbox" ${{SEL[d.index]?'checked':''}} onchange="SEL[${{d.index}}]=this.checked;render()"> 加入备选</label>
    </div>`;
  }}).join('');
  document.getElementById('nsel').textContent=Object.values(SEL).filter(Boolean).length;
}}
function exportSel(){{
  const items=DATA.filter(d=>SEL[d.index]);
  if(!items.length){{alert('请先勾选达人');return;}}
  const txt='## 勾选的候选\\n'+items.map(d=>`- **${{d.name}}** (${{d.slot_id||'无槽位'}} / ${{d.platform}} / ${{d.exact_id}} | ${{d.content_type}} × ${{d.creator_type}} | ${{d.reach_display}})`).join('\\n');
  if(navigator.clipboard&&window.isSecureContext){{navigator.clipboard.writeText(txt).then(()=>alert('已复制')).catch(()=>{{document.getElementById('mtxt').value=txt;document.getElementById('md').classList.add('open');}});}}
  else{{document.getElementById('mtxt').value=txt;document.getElementById('md').classList.add('open');}}
}}
render();
</script>
</body>
</html>"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(doc, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Workbench Creators - 达人 5 维核验、槽位匹配与样本资格门禁")
    parser.add_argument("--input", required=True, help="UTF-8 输入 JSON（达人列表、槽位候选或 browser-cards.json）")
    parser.add_argument("--out", help="输出结构化核验结果 JSON 路径")
    parser.add_argument("--out-csv", help="输出 Excel 友好 UTF-8-SIG CSV 表格路径")
    parser.add_argument("--out-md", help="输出简洁 Markdown 汇总表路径")
    parser.add_argument("--render-board", help="可选：按需生成离线 HTML 达人看图选品看板")
    parser.add_argument("--embed-images", action="store_true", help="将本地头像/封面内嵌为 base64")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        print(json.dumps({"ok": False, "error": f"输入文件不存在: {in_path}"}, ensure_ascii=False), file=sys.stderr)
        return 2

    payload = json.loads(in_path.read_text(encoding="utf-8-sig"))
    result = qualify_records(payload)

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if args.out_csv:
        export_csv(result, Path(args.out_csv))

    if args.out_md:
        export_md(result, Path(args.out_md))

    if args.render_board:
        render_standalone_board(result, Path(args.render_board), embed_images=args.embed_images)

    print(
        json.dumps(
            {
                "ok": True,
                "project": result["project"],
                "slot_id": result.get("slot_id") or "",
                "summary": result["summary"],
                "out": args.out,
                "out_csv": args.out_csv,
                "out_md": args.out_md,
                "board": args.render_board,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
