#!/usr/bin/env python3
"""
Creative Toolkit v2 - 单文件离线 HTML 交互看板与小白启动器生成器（无外部 CDN）
子命令:
  1. idea-board    : 脑暴点子选品墙（保留/砍掉/批注，一键导出决策 Markdown）
  2. creator-board : 达人 5 维核验与选品墙（支持 --embed-images base64 内嵌图片原件）
  3. launcher      : 面向非技术策划团队的可视化场景启动器（模型/Agent 无关）
"""

import argparse
import base64
import html
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


BASE_CSS = """
:root {
  --bg: #f6f7fb;
  --card: #ffffff;
  --text: #181c25;
  --muted: #646d7e;
  --border: #e4e8f0;
  --accent: #e0243c;
  --accent-soft: #fff0f2;
  --ok: #0f9d58;
  --ok-soft: #e8f7ef;
  --warn: #d97706;
  --warn-soft: #fef3c7;
  --bad: #dc2626;
  --bad-soft: #fee2e2;
  --shadow: 0 6px 20px rgba(24, 28, 37, 0.06);
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.55;
  padding-bottom: 92px;
}
.topbar {
  background: #141821;
  color: #fff;
  padding: 20px 28px;
  border-bottom: 4px solid var(--accent);
}
.topbar h1 { margin: 0 0 4px; font-size: 22px; font-weight: 700; }
.topbar p { margin: 0; color: #b7c0d1; font-size: 13px; }
.wrap { max-width: 1320px; margin: 22px auto; padding: 0 20px; }
.toolbar {
  display: flex; flex-wrap: wrap; gap: 10px; align-items: center;
  background: var(--card); border: 1px solid var(--border);
  border-radius: 12px; padding: 12px 16px; margin-bottom: 18px;
}
.pill {
  display: inline-block; padding: 3px 10px; border-radius: 999px;
  font-size: 12px; font-weight: 600; background: #eef1f6; color: #364152;
}
.pill.ok { background: var(--ok-soft); color: var(--ok); }
.pill.warn { background: var(--warn-soft); color: var(--warn); }
.pill.bad { background: var(--bad-soft); color: var(--bad); }
.pill.accent { background: var(--accent-soft); color: var(--accent); }
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
  gap: 16px;
}
.card {
  background: var(--card); border: 1px solid var(--border);
  border-radius: 14px; padding: 16px; box-shadow: var(--shadow);
  display: flex; flex-direction: column; gap: 10px;
  transition: border-color .15s ease, transform .15s ease;
}
.card.state-keep { border-color: var(--ok); box-shadow: 0 8px 24px rgba(15, 157, 88, 0.12); }
.card.state-cut { opacity: 0.56; border-color: #d1d5db; }
.card.state-hold { border-color: var(--warn); }
.btn {
  border: 1px solid var(--border); background: #fff; color: var(--text);
  border-radius: 8px; padding: 7px 12px; font-size: 13px; font-weight: 600;
  cursor: pointer; transition: all .12s ease;
}
.btn:hover { border-color: #9aa5b5; }
.btn.active-keep { background: var(--ok); color: #fff; border-color: var(--ok); }
.btn.active-cut { background: #4b5563; color: #fff; border-color: #4b5563; }
.btn.active-hold { background: var(--warn); color: #fff; border-color: var(--warn); }
.btn.primary { background: var(--accent); color: #fff; border-color: var(--accent); }
.btn.primary:hover { filter: brightness(0.94); }
textarea, input[type="text"], select {
  width: 100%; border: 1px solid var(--border); border-radius: 8px;
  padding: 8px 10px; font-family: inherit; font-size: 13px; background: #fafbfd;
}
textarea:focus, input:focus { outline: 2px solid rgba(224, 36, 60, 0.22); border-color: var(--accent); }
.sticky-bar {
  position: fixed; left: 0; right: 0; bottom: 0;
  background: rgba(20, 24, 33, 0.96); color: #fff;
  padding: 12px 24px; display: flex; justify-content: space-between; align-items: center;
  gap: 12px; z-index: 50; border-top: 1px solid #2c3444;
}
.modal-backdrop {
  display: none; position: fixed; inset: 0; background: rgba(0, 0, 0, 0.55);
  z-index: 99; align-items: center; justify-content: center; padding: 20px;
}
.modal-backdrop.open { display: flex; }
.modal {
  background: #fff; color: var(--text); border-radius: 14px; max-width: 760px;
  width: 100%; padding: 20px; box-shadow: 0 20px 60px rgba(0, 0, 0, 0.25);
}
.modal pre, .modal textarea { font-family: Consolas, monospace; font-size: 12px; }
"""

CLIPBOARD_JS = """
function copyWithFallback(text, title) {
  const showModal = (msg) => {
    document.getElementById('modal-title').textContent = title || '请手动复制下方内容（Ctrl+C）';
    const box = document.getElementById('modal-text');
    box.value = text;
    document.getElementById('copy-modal').classList.add('open');
    setTimeout(() => { box.focus(); box.select(); }, 50);
    if (msg) document.getElementById('modal-tip').textContent = msg;
  };
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(text).then(() => {
      toast('已复制到剪贴板，可直接粘贴回 Agent 对话框');
    }).catch(() => showModal('本地文件权限限制了自动剪贴板，请直接 Ctrl+C 复制：'));
  } else {
    showModal('本地离线页面请按 Ctrl+C 复制以下内容并粘贴给你的 Agent：');
  }
}
function toast(msg) {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = msg;
  el.style.display = 'block';
  clearTimeout(window.__toastTimer);
  window.__toastTimer = setTimeout(() => { el.style.display = 'none'; }, 2800);
}
function closeModal() {
  document.getElementById('copy-modal').classList.remove('open');
}
"""

MODAL_HTML = """
<div id="toast" style="display:none;position:fixed;top:18px;right:20px;background:#0f9d58;color:#fff;padding:10px 16px;border-radius:10px;font-size:13px;font-weight:600;z-index:120;box-shadow:0 8px 24px rgba(0,0,0,0.2);"></div>
<div id="copy-modal" class="modal-backdrop" onclick="if(event.target===this)closeModal()">
  <div class="modal">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
      <strong id="modal-title" style="font-size:16px;">复制内容</strong>
      <button class="btn" onclick="closeModal()">关闭</button>
    </div>
    <p id="modal-tip" style="margin:0 0 10px;font-size:13px;color:#646d7e;"></p>
    <textarea id="modal-text" rows="12" readonly></textarea>
  </div>
</div>
"""


def _script_json(value: Any) -> str:
    # Keep text data inside the script block even when a title contains HTML.
    return json.dumps(value, ensure_ascii=False).replace("<", r"\u003c")


def _image_uri(source: str, embed: bool) -> str:
    """Only use local raster images. Embedding keeps the original bytes."""
    if not source or str(source).replace("\\", "/").startswith("//"):
        return ""
    path = Path(source)
    if not path.is_file():
        return ""
    with path.open("rb") as stream:
        header = stream.read(12)
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif header.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif header.startswith((b"GIF87a", b"GIF89a")):
        mime = "image/gif"
    elif header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        mime = "image/webp"
    else:
        return ""
    if not embed:
        return path.resolve().as_uri()
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def render_idea_board(data: Any, out_path: Path) -> Dict[str, Any]:
    if isinstance(data, dict):
        project = data.get("project", "未命名项目")
        ideas = data.get("ideas", [])
    elif isinstance(data, list):
        project = "未命名项目"
        ideas = data
    else:
        raise ValueError("ideas JSON 必须为数组或含 ideas 数组的对象")

    normalized = []
    for i, item in enumerate(ideas, start=1):
        normalized.append(
            {
                "row": i,
                "id": str(item.get("id") or f"IDEA-{i:02d}"),
                "title": str(item.get("title") or item.get("direction") or f"备选点子 {i}"),
                "hook": str(item.get("hook") or item.get("one_liner") or ""),
                "stimulus": str(item.get("stimulus") or item.get("source") or "待补依据"),
                "scene": str(item.get("scene") or item.get("visual") or ""),
                "tags": item.get("tags") or [],
            }
        )

    payload_json = _script_json(normalized)
    safe_proj = html.escape(str(project))

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>点子筛选看板 - {safe_proj}</title>
<style>{BASE_CSS}
.idea-title {{ font-size: 16px; font-weight: 700; margin: 0; }}
.idea-hook {{ background: #fff7f8; border-left: 3px solid var(--accent); padding: 8px 10px; border-radius: 6px; font-size: 13.5px; font-weight: 600; }}
.meta-row {{ font-size: 12.5px; color: var(--muted); }}
.btn-group {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }}
</style>
</head>
<body>
<div class="topbar">
  <h1>脑暴点子选品看板 · {safe_proj}</h1>
  <p>离线内网可用 · 点选保留/砍掉并填写一句批注，点右下角复制决策发回给 Agent</p>
</div>
<div class="wrap">
  <div class="toolbar">
    <span class="pill">共 <strong id="cnt-total">0</strong> 个点子</span>
    <span class="pill ok">👍 保留 <strong id="cnt-keep">0</strong></span>
    <span class="pill warn">🤔 待定 <strong id="cnt-hold">0</strong></span>
    <span class="pill bad">✂️ 砍掉 <strong id="cnt-cut">0</strong></span>
    <div style="margin-left:auto;display:flex;gap:8px;">
      <button class="btn" onclick="setAll('keep')">全部保留</button>
      <button class="btn" onclick="setAll('')">清空状态</button>
    </div>
  </div>
  <div id="grid" class="grid"></div>
</div>
<div class="sticky-bar">
  <div style="font-size:13px;">已选择 <strong id="bar-keep">0</strong> 个保留点子 · 批注将一并导出</div>
  <div style="display:flex;gap:10px;">
    <button class="btn" onclick="exportDecisions('json')">复制 JSON</button>
    <button class="btn primary" onclick="exportDecisions('md')">复制我的决策清单（Markdown）</button>
  </div>
</div>
{MODAL_HTML}
<script>
const PROJECT = {_script_json(str(project))};
const IDEAS = {payload_json};
const state = {{}};
IDEAS.forEach(x => state[x.row] = {{ status: '', note: '' }});

function escapeHtml(s) {{
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}

function render() {{
  const grid = document.getElementById('grid');
  grid.innerHTML = IDEAS.map(item => {{
    const st = state[item.row];
    const cls = st.status ? 'state-' + st.status : '';
    const tags = (item.tags || []).map(t => `<span class="pill">${{escapeHtml(t)}}</span>`).join(' ');
    return `
      <div class="card ${{cls}}" id="card-${{item.row}}">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <span class="pill accent">${{escapeHtml(item.id)}}</span>
          <div>${{tags}}</div>
        </div>
        <h3 class="idea-title">${{escapeHtml(item.title)}}</h3>
        ${{item.hook ? `<div class="idea-hook">${{escapeHtml(item.hook)}}</div>` : ''}}
        <div class="meta-row"><strong>社区刺激物/依据：</strong>${{escapeHtml(item.stimulus)}}</div>
        ${{item.scene ? `<div class="meta-row"><strong>成片画面：</strong>${{escapeHtml(item.scene)}}</div>` : ''}}
        <div class="btn-group">
          <button class="btn ${{st.status==='keep'?'active-keep':''}}" onclick="pick(${{item.row}},'keep')">👍 保留</button>
          <button class="btn ${{st.status==='hold'?'active-hold':''}}" onclick="pick(${{item.row}},'hold')">🤔 待定</button>
          <button class="btn ${{st.status==='cut'?'active-cut':''}}" onclick="pick(${{item.row}},'cut')">✂️ 砍掉</button>
        </div>
        <textarea rows="2" placeholder="可选批注（例如：保留但换个不破梗的说法 / 把这里的人换成真玩家）" oninput="setNote(${{item.row}}, this.value)">${{escapeHtml(st.note)}}</textarea>
      </div>`;
  }}).join('');
  updateCounts();
}}

function pick(id, st) {{
  state[id].status = (state[id].status === st) ? '' : st;
  render();
}}
function setNote(id, val) {{ state[id].note = val; }}
function setAll(st) {{ IDEAS.forEach(x => state[x.row].status = st); render(); }}

function updateCounts() {{
  const vals = Object.values(state);
  const k = vals.filter(v => v.status === 'keep').length;
  const h = vals.filter(v => v.status === 'hold').length;
  const c = vals.filter(v => v.status === 'cut').length;
  document.getElementById('cnt-total').textContent = IDEAS.length;
  document.getElementById('cnt-keep').textContent = k;
  document.getElementById('cnt-hold').textContent = h;
  document.getElementById('cnt-cut').textContent = c;
  document.getElementById('bar-keep').textContent = k;
}}

function exportDecisions(fmt) {{
  const out = IDEAS.map(item => ({{
    id: item.id,
    title: item.title,
    decision: state[item.row].status || 'unreviewed',
    note: state[item.row].note.trim()
  }}));
  if (fmt === 'json') {{
    copyWithFallback(JSON.stringify({{ project: PROJECT, decisions: out }}, null, 2), '复制决策 JSON');
    return;
  }}
  const kept = out.filter(x => x.decision === 'keep');
  const held = out.filter(x => x.decision === 'hold');
  const cut = out.filter(x => x.decision === 'cut');
  let md = `## 点子筛选结论（${{PROJECT}}）\\n\\n`;
  md += `### 👍 保留推进（${{kept.length}}）\\n`;
  kept.forEach(x => md += `- **${{x.id}} ${{x.title}}**${{x.note ? '｜批注：' + x.note : ''}}\\n`);
  if (held.length) {{
    md += `\\n### 🤔 待定调整（${{held.length}}）\\n`;
    held.forEach(x => md += `- **${{x.id}} ${{x.title}}**${{x.note ? '｜批注：' + x.note : ''}}\\n`);
  }}
  if (cut.length) {{
    md += `\\n### ✂️ 明确砍掉（${{cut.length}}）\\n`;
    cut.forEach(x => md += `- ${'{'}x.id{'}'} ${'{'}x.title{'}'}${{x.note ? '（原因：' + x.note + '）' : ''}}\\n`);
  }}
  copyWithFallback(md, '复制决策 Markdown');
}}
{CLIPBOARD_JS}
render();
</script>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(doc, encoding="utf-8")
    return {"ok": True, "out": str(out_path), "idea_count": len(normalized)}


def render_creator_board(data: Any, out_path: Path, embed_images: bool = False) -> Dict[str, Any]:
    if isinstance(data, dict):
        project = data.get("project", "达人核验选品")
        raw_creators = data.get("creators") or data.get("records") or []
    elif isinstance(data, list):
        project = "达人核验选品"
        raw_creators = data
    else:
        raise ValueError("creators JSON 必须为数组或含 creators/records 数组的对象")

    cards = []
    for i, c in enumerate(raw_creators, start=1):
        avatar_src = c.get("avatar_path") or c.get("verified_avatar_path") or ""
        cover_src = c.get("cover_path") or c.get("representative_cover_path") or ""
        avatar_uri = _image_uri(avatar_src, embed_images)
        cover_uri = _image_uri(cover_src, embed_images)
        exact_id = c.get("exact_id") or c.get("id")
        valid_id = isinstance(exact_id, str) and bool(exact_id.strip())
        platform = str(c.get("platform") or "待核")

        status = str(c.get("qualification_status") or c.get("status") or "review_required")
        if (not valid_id or platform == "待核") and not status.startswith("rejected"):
            status = "review_required"
        cards.append(
            {
                "row": i,
                "slot_id": str(c.get("slot_id") or ""),
                "id": exact_id.strip() if valid_id else "待核",
                "name": str(c.get("name") or c.get("author") or f"达人 {i}"),
                "platform": platform,
                "fans": c.get("fans_display") or c.get("fans") or "待核",
                "reach": c.get("reach_display") or c.get("views") or c.get("likes") or "待核",
                "quote": c.get("quote") or "未填",
                "content_type": str(c.get("content_type") or "待归类"),
                "creator_type": str(c.get("creator_type") or "待归类"),
                "commercial_status": str(c.get("commercial_status") or "unverified"),
                "status": status,
                "reasons": c.get("reasons") or c.get("warnings") or [],
                "proposed_hook": str(c.get("proposed_hook") or c.get("title") or ""),
                "source_url": str(c.get("source_url") or c.get("url") or ""),
                "avatar_uri": avatar_uri,
                "cover_uri": cover_uri,
            }
        )

    payload_json = _script_json(cards)
    safe_proj = html.escape(str(project))

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>达人核验选品看板 - {safe_proj}</title>
<style>{BASE_CSS}
.cr-head {{ display:flex; align-items:center; gap:10px; }}
.avatar {{ width:44px; height:44px; border-radius:50%; object-fit:cover; background:#e5e7eb; flex-shrink:0; display:flex; align-items:center; justify-content:center; font-weight:700; color:#4b5563; }}
.cover-box {{ width:100%; aspect-ratio:16/9; border-radius:10px; overflow:hidden; background:#eef1f6; display:flex; align-items:center; justify-content:center; color:#7b8496; font-size:12px; }}
.cover-box img {{ width:100%; height:100%; object-fit:cover; }}
.stats {{ display:grid; grid-template-columns:repeat(3,1fr); gap:6px; background:#f8fafc; border-radius:8px; padding:8px; font-size:12px; }}
.reason-list {{ margin:0; padding-left:18px; font-size:12px; color:#6b7280; }}
.pick-row {{ display:flex; align-items:center; justify-content:space-between; gap:8px; padding-top:6px; border-top:1px dashed var(--border); }}
</style>
</head>
<body>
<div class="topbar">
  <h1>达人候选看板 · {safe_proj}</h1>
  <p>展示输入的核验结果，先用 creator_qualify.py 筛查。勾选只代表候选意向，合作状态另核。</p>
</div>
<div class="wrap">
  <div class="toolbar">
    <select id="f-status" style="width:auto;" onchange="render()">
      <option value="all">全部核验状态</option>
      <option value="qualified">✅ 仅看合格</option>
      <option value="review_required">⚠️ 仅看待复核</option>
      <option value="rejected">🚫 仅看已拦截</option>
    </select>
    <select id="f-plat" style="width:auto;" onchange="render()">
      <option value="all">全部平台</option>
      <option value="douyin">抖音</option>
      <option value="bilibili">B站</option>
    </select>
    <input id="f-q" type="text" placeholder="搜索达人昵称 / ID / 内容分类..." style="max-width:260px;" oninput="render()">
    <span class="pill ok">合格 <strong id="c-ok">0</strong></span>
    <span class="pill warn">待复核 <strong id="c-warn">0</strong></span>
    <span class="pill bad">已拦截 <strong id="c-bad">0</strong></span>
    <button class="btn" style="margin-left:auto;" onclick="selectAllQualified()">全选筛选范围内的合格项</button>
  </div>
  <div id="grid" class="grid"></div>
</div>
<div class="sticky-bar">
  <div style="font-size:13px;">已勾选入围 <strong id="bar-sel">0</strong> 位达人</div>
  <div style="display:flex;gap:10px;">
    <button class="btn" onclick="exportSelected('json')">复制候选 JSON</button>
    <button class="btn primary" onclick="exportSelected('md')">复制候选清单（Markdown）</button>
  </div>
</div>
{MODAL_HTML}
<script>
const CREATORS = {payload_json};
const picked = {{}};
CREATORS.forEach(c => picked[c.row] = {{ selected: false, note: '' }});

function escapeHtml(s) {{
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}

function statusBadge(st) {{
  if (st === 'slot_candidate' || st === 'qualified_marketing') return st === 'slot_candidate' ? '<span class="pill ok">槽位候选</span>' : '<span class="pill ok">已核营销样本</span>';
  if (st === 'rejected' || st === 'rejected_low_reach') return '<span class="pill bad">🚫 已拦截</span>';
  return '<span class="pill warn">⚠️ 待复核</span>';
}}
function statusGroup(st) {{
  if (st === 'slot_candidate' || st === 'qualified_marketing') return 'qualified';
  if (st === 'rejected' || st === 'rejected_low_reach') return 'rejected';
  return 'review_required';
}}

let visible = [];
function render() {{
  const fst = document.getElementById('f-status').value;
  const fpl = document.getElementById('f-plat').value;
  const fq = document.getElementById('f-q').value.trim().toLowerCase();

  document.getElementById('c-ok').textContent = CREATORS.filter(c => statusGroup(c.status)==='qualified').length;
  document.getElementById('c-warn').textContent = CREATORS.filter(c => statusGroup(c.status)==='review_required').length;
  document.getElementById('c-bad').textContent = CREATORS.filter(c => statusGroup(c.status)==='rejected').length;

  const list = CREATORS.filter(c => {{
    if (fst !== 'all' && statusGroup(c.status) !== fst) return false;
    if (fpl !== 'all' && c.platform.toLowerCase() !== fpl) return false;
    if (fq && !(c.name + ' ' + c.id + ' ' + c.content_type + ' ' + c.creator_type + ' ' + c.proposed_hook).toLowerCase().includes(fq)) return false;
    return true;
  }});

  visible = list;
  document.getElementById('grid').innerHTML = list.map(c => {{
    const pk = picked[c.row];
    const avHtml = c.avatar_uri
      ? `<img class="avatar" src="${{c.avatar_uri}}" alt="">`
      : `<div class="avatar">${{escapeHtml(c.name.slice(0,2))}}</div>`;
    const covHtml = c.cover_uri
      ? `<img src="${{c.cover_uri}}" alt="">`
      : `<span>无本地封面图（需补采）</span>`;
    const reasonsHtml = (c.reasons || []).length
      ? `<ul class="reason-list">${{c.reasons.map(r => `<li>${{escapeHtml(r)}}</li>`).join('')}}</ul>` : '';
    return `
      <div class="card ${{pk.selected ? 'state-keep' : ''}}">
        <div class="cr-head">
          ${{avHtml}}
          <div style="min-width:0;flex:1;">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <strong style="font-size:15px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${{escapeHtml(c.name)}}</strong>
              ${{statusBadge(c.status)}}
            </div>
            <div style="font-size:12px;color:#646d7e;">${{escapeHtml(c.platform)}} · ID: ${{escapeHtml(c.id)}} ${{escapeHtml(c.slot_id)}}</div>
          </div>
        </div>
        <div class="cover-box">${{covHtml}}</div>
        <div style="display:flex;flex-wrap:wrap;gap:6px;">
          <span class="pill accent">${{escapeHtml(c.content_type)}} × ${{escapeHtml(c.creator_type)}}</span>
          <span class="pill">${{escapeHtml(c.commercial_status)}}</span>
        </div>
        <div class="stats">
          <div><div style="color:#646d7e;">粉丝</div><strong>${{escapeHtml(c.fans)}}</strong></div>
          <div><div style="color:#646d7e;">传播表现</div><strong>${{escapeHtml(c.reach)}}</strong></div>
          <div><div style="color:#646d7e;">刊例/状态</div><strong>${{escapeHtml(c.quote)}}</strong></div>
        </div>
        ${{c.proposed_hook ? `<div style="font-size:13px;"><strong>拟议标题/戏眼：</strong>${{escapeHtml(c.proposed_hook)}}</div>` : ''}}
        ${{reasonsHtml}}
        <div class="pick-row">
          <label style="display:flex;align-items:center;gap:6px;font-size:13px;font-weight:600;cursor:pointer;">
            <input type="checkbox" ${{statusGroup(c.status)==='rejected' ? 'disabled' : ''}} ${{pk.selected ? 'checked' : ''}} onchange="togglePick(${{c.row}}, this.checked)"> 加入复核清单
          </label>
        </div>
        <input type="text" placeholder="可选批注（如：调去 P7 嘴硬组 / 补核星图报价）" value="${{escapeHtml(pk.note)}}" oninput="picked[${{c.row}}].note=this.value">
      </div>`;
  }}).join('');
  updateBar();
}}

function togglePick(id, val) {{ picked[id].selected = val; render(); }}
function selectAllQualified() {{
  visible.forEach(c => {{ if (statusGroup(c.status) === 'qualified') picked[c.row].selected = true; }});
  render();
}}
function updateBar() {{
  document.getElementById('bar-sel').textContent = Object.values(picked).filter(x => x.selected).length;
}}

function exportSelected(fmt) {{
  const chosen = CREATORS.filter(c => picked[c.row].selected).map(c => ({{
    id: c.id, name: c.name, platform: c.platform, slot_id: c.slot_id, qualification_status: c.status,
    content_type: c.content_type, creator_type: c.creator_type,
    commercial_status: c.commercial_status, proposed_hook: c.proposed_hook,
    note: picked[c.row].note.trim()
  }}));
  if (!chosen.length) {{ toast('请先至少勾选一位达人'); return; }}
  if (fmt === 'json') {{
    copyWithFallback(JSON.stringify(chosen, null, 2), '复制候选达人 JSON');
    return;
  }}
  let md = `## 本轮候选达人（共 ${{chosen.length}} 位）\\n\\n`;
  chosen.forEach(c => {{
    md += `- **${{c.name}}**（${{c.platform}} / ID: \\`${{c.id}}\\`｜${{c.slot_id}} ${{c.qualification_status}} · ${{c.commercial_status}}｜${{c.content_type}} × ${{c.creator_type}}）${{c.proposed_hook ? '：' + c.proposed_hook : ''}}${{c.note ? '｜批注：' + c.note : ''}}\\n`;
  }});
  copyWithFallback(md, '复制候选达人 Markdown');
}}
{CLIPBOARD_JS}
render();
</script>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(doc, encoding="utf-8")
    return {"ok": True, "out": str(out_path), "creator_count": len(cards), "embedded_images": embed_images}


def render_launcher(out_path: Path) -> Dict[str, Any]:
    scenarios = [
        {
            "id": "entry-1",
            "badge": "入口 1 · 从零破冰",
            "title": "只有 Brief，帮我找创意方向",
            "desc": "整理 Brief、官方资料与玩家原声，标出证据缺口，再提炼备选方向。",
            "fields": [
                {"key": "brief", "label": "Brief / Q&A 文件路径或粘贴核心需求", "placeholder": "例如：D:\\项目\\需求单brief.xlsx"},
                {"key": "extra", "label": "特别要求（可选）", "placeholder": "例如：先给 3 个差异方向，不要写整份方案"},
            ],
            "template": "请先读取 Creative Toolkit v2 的 ENTRY.md，按【入口 1：空白 Brief 找方向】执行：\n1. 我的 Brief/需求在这里：{brief}\n2. 额外要求：{extra}\n注意：按 L0 整理 intel-brief.md，标注来源和缺口，不读旧案。先给 2–3 个方向，交付前按 L1 复核。",
        },
        {
            "id": "entry-2",
            "badge": "入口 2 · 人机协同（最常用）",
            "title": "我有脑图/大方向，顺着扩写并配真达人",
            "desc": "锁死我们内部已经拍板的大方向，不另起炉灶！只补可拍画面、台词戏眼，并核验匹配真实达人。",
            "fields": [
                {"key": "direction", "label": "脑图文件 / 我们已定的大方向", "placeholder": "例如：D:\\项目\\脑图.md 或 #核心主话题示例#"},
                {"key": "kol", "label": "达人推荐表或平台倾向（可选）", "placeholder": "例如：抖音 > B站，参考 达人推荐.xlsx"},
            ],
            "template": "请先读取 Creative Toolkit v2 的 ENTRY.md，按【入口 2：顺着人的脑图/方向扩写】执行：\n1. 锁死我方已定方向（严禁推翻重来）：{direction}\n2. 达人需求与表格：{kol}\n请只帮我丰富可拍的镜头、台词与节目效果，如有达人候选，调用 creator_qualify.py 辅助筛查，否则先留槽位。",
        },
        {
            "id": "entry-3",
            "badge": "入口 3 · 局部精修",
            "title": "单页 / 单句文案打磨",
            "desc": "只改指定的某一页或某几句标题，按你想要的火候出 3-5 个变体供挑选，不动其他页面。",
            "fields": [
                {"key": "target", "label": "要改的页面/原句", "placeholder": "例如：第 8 页情绪短片页，原句是……"},
                {"key": "tone", "label": "想要的质感/方向", "placeholder": "例如：九分克制+一分圈内双关，别提前破梗"},
            ],
            "template": "请按 Creative Toolkit v2 【入口 3：单页/单句打磨】执行：\n1. 待修改对象：{target}\n2. 我想要的感觉：{tone}\n请只针对这一处出 4 组不同火候的变体供我挑选，不要改动其他已定页面。",
        },
        {
            "id": "entry-4",
            "badge": "入口 4 · 直推比稿 PPT",
            "title": "定稿文案 / 脑图直接排版进公司母版",
            "desc": "彻底关闭 AI 创意改写！有指定模板时沿用外框和字阶，保留原文并按需写入演讲备注。",
            "fields": [
                {"key": "copy", "label": "定稿文案 / 脑图路径", "placeholder": "例如：D:\\项目\\定稿文案.md"},
                {"key": "tpl", "label": "公司参考母版 PPTX 路径（可选）", "placeholder": "例如：D:\\项目\\参考母版\\品牌参考模板.pptx"},
            ],
            "template": "请按 Creative Toolkit v2 【入口 4：脑图/定稿文案直推母版 PPT】执行（创意大脑保持休眠，严禁擅改我方定稿）：\n1. 文案底稿：{copy}\n2. 指定母版（未提供时按内容布局）：{tpl}\n要求：定稿原文保留、可交付的演讲稿写进 Speaker Notes（可用 pptx_template_kit.py set-notes），交付前跑 hygiene_lint.py --pptx-audit。",
        },
        {
            "id": "entry-5",
            "badge": "入口 5 · 接管手改",
            "title": "接管我刚在 PPT/WPS 里手改的新版",
            "desc": "以你刚保存的最新 PPTX 为唯一事实源，只修改你本轮指定的页面或问题，绝不回退或覆盖你手调的排版。",
            "fields": [
                {"key": "pptx", "label": "最新保存的 PPTX 路径", "placeholder": "例如：D:\\项目\\提案_v14_我改过.pptx"},
                {"key": "req", "label": "本轮修改要求", "placeholder": "例如：第 6 页补齐达人头像，全篇统一双数字号，末尾加一页话题排期"},
            ],
            "template": "请按 Creative Toolkit v2 【入口 5：接管人类手改 PPTX 精修】执行：\n1. 最新事实源 PPTX（请以此文件为准，另存新版不要覆盖原件）：{pptx}\n2. 本轮只改：{req}\n改完后请用 pptx_template_kit.py audit-deck 和 hygiene_lint.py --pptx-audit 检查并截图核对。",
        },
        {
            "id": "tool-cover",
            "badge": "工具 · 零成本出图",
            "title": "本地合成达人爆款封面 / 台词切片",
            "desc": "不花付费生图积分、不传外网：直接拿达人真脸/VUP抠图 + 游戏底图 + 大花字或台词气泡出图。",
            "fields": [
                {"key": "assets", "label": "素材目录或人物/底图路径", "placeholder": "例如：D:\\项目\\work\\素材\\"},
                {"key": "title", "label": "封面标题或台词文案", "placeholder": "例如：开局立下Flag，不到三分钟直接破防?!"},
            ],
            "template": "请调用 Workbench 的 cover_compose.py 本地零成本合成封面/切片（不要调用付费生图）：\n1. 素材位置：{assets}\n2. 画面文案：{title}\n合成后请用看图工具回看一遍，确认文字无遮挡、人物无裁脸且比例准确。",
        },
        {
            "id": "tool-sync",
            "badge": "同步 · GitHub 更新",
            "title": "从 GitHub 同步最新工具包（不覆盖我的本机配置）",
            "desc": "拉取最新创意工具与脚本更新，自动保留你电脑上已登录的浏览器授权、星图会话与私有生图设置。",
            "fields": [
                {"key": "repo", "label": "GitHub 仓库 / 分支（可选）", "placeholder": "留空则按当前已绑定仓库与分支更新"},
            ],
            "template": "请帮我检查并从 GitHub 更新 Creative Toolkit 与 Workbench 工具层：{repo}\n要求：先对比版本差异，绝不覆盖我本机现有的账号、浏览器登录状态和私有配置；更新后跑一次自检并告诉我新增了什么能力。",
        },
    ]

    scenarios_json = json.dumps(scenarios, ensure_ascii=False)
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>创意工作台 · 离线场景启动器</title>
<style>{BASE_CSS}
.sc-badge {{ font-size:12px; font-weight:700; color:var(--accent); }}
.sc-title {{ font-size:17px; font-weight:700; margin:2px 0; }}
.sc-desc {{ font-size:13px; color:var(--muted); margin:0 0 4px; }}
.field-lbl {{ font-size:12px; font-weight:600; color:#374151; margin-bottom:4px; display:block; }}
</style>
</head>
<body>
<div class="topbar">
  <h1>广告创意工作台 · 零门槛场景启动器（离线内网版）</h1>
  <p>不用记任何命令或术语 · 选一个你现在手里的工作场景，填两行路径，一键复制给 Gemini 或 Codex 对话框即可</p>
</div>
<div class="wrap">
  <div id="grid" class="grid"></div>
</div>
{MODAL_HTML}
<script>
const SCENARIOS = {scenarios_json};
function escapeHtml(s) {{
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}}
function render() {{
  document.getElementById('grid').innerHTML = SCENARIOS.map(sc => `
    <div class="card">
      <div class="sc-badge">${{escapeHtml(sc.badge)}}</div>
      <h3 class="sc-title">${{escapeHtml(sc.title)}}</h3>
      <p class="sc-desc">${{escapeHtml(sc.desc)}}</p>
      ${{sc.fields.map(f => `
        <div>
          <label class="field-lbl">${{escapeHtml(f.label)}}</label>
          <input type="text" id="${{sc.id}}-${{f.key}}" placeholder="${{escapeHtml(f.placeholder)}}">
        </div>
      `).join('')}}
      <button class="btn primary" style="margin-top:auto;" onclick="buildAndCopy('${{sc.id}}')">一键生成并复制指令</button>
    </div>
  `).join('');
}}
function buildAndCopy(id) {{
  const sc = SCENARIOS.find(s => s.id === id);
  let txt = sc.template;
  sc.fields.forEach(f => {{
    const v = (document.getElementById(`${{id}}-${{f.key}}`).value || '').trim() || '（待我在对话框补充）';
    txt = txt.replace('{{' + f.key + '}}', () => v);
  }});
  copyWithFallback(txt, '复制指令发给 Agent');
}}
{CLIPBOARD_JS}
render();
</script>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(doc, encoding="utf-8")
    return {"ok": True, "out": str(out_path), "scenarios": len(scenarios)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Creative Toolkit v2 - 离线 HTML 交互看板与启动器")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_idea = sub.add_parser("idea-board", help="生成离线点子勾选看板")
    p_idea.add_argument("--input", required=True)
    p_idea.add_argument("--out", required=True)

    p_cr = sub.add_parser("creator-board", help="生成离线达人核验选品看板")
    p_cr.add_argument("--input", required=True)
    p_cr.add_argument("--out", required=True)
    p_cr.add_argument("--embed-images", action="store_true", help="把本地头像/封面原样内嵌为 base64（单文件转发不裂图）")

    p_ln = sub.add_parser("launcher", help="生成非技术团队离线启动器页面")
    p_ln.add_argument("--out", required=True)

    args = parser.parse_args()
    if Path(args.out).suffix.lower() not in {".html", ".htm"}:
        parser.error("请指定 HTML 输出路径")
    if args.cmd == "idea-board":
        data = json.loads(Path(args.input).read_text(encoding="utf-8-sig"))
        res = render_idea_board(data, Path(args.out))
    elif args.cmd == "creator-board":
        data = json.loads(Path(args.input).read_text(encoding="utf-8-sig"))
        res = render_creator_board(data, Path(args.out), embed_images=args.embed_images)
    else:
        res = render_launcher(Path(args.out))

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
