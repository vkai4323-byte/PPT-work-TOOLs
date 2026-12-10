#!/usr/bin/env python3
"""
Workbench Creators - 零成本本地爆款封面 / 台词切片 / 拼图合成 CLI（宿主无关）
功能：
  - 基于 Pillow 本地合成 3 类提案示意视觉图：
      1. viral_cover    : 底图 + 真人/VUP抠图(可选白边) + 粗描边撞色大花字
      2. dialogue_slice : 视频帧 + 底部电影暗角 + 高对比双色字幕或圆角台词气泡
      3. collage_grid   : 多人圆角卡片/主副封面拼贴 + 姓名胶囊 + 顶部大花字
  - 使用已准备的透明素材或原始底图，合成过程在本机完成
  - 输出图片的同时落盘同名 .meta.json（强制标明 asset_kind="local_composite_concept"）
"""

import argparse
import hashlib
import json
import os
import sys
import tempfile
from math import gcd
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


FONT_FALLBACKS = [
    os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Fonts\HanYiQiHei-105Jian-Regular-2.ttf"),
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_color(val: Any, default: Tuple[int, int, int, int] = (255, 255, 255, 255)) -> Tuple[int, int, int, int]:
    if isinstance(val, (list, tuple)):
        if len(val) == 3:
            return (int(val[0]), int(val[1]), int(val[2]), 255)
        if len(val) == 4:
            return (int(val[0]), int(val[1]), int(val[2]), int(val[3]))
    if isinstance(val, str):
        s = val.strip().lstrip("#")
        if len(s) == 6:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), 255)
        if len(s) == 8:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))
    return default


def resolve_font(preferred: Optional[str], size: int) -> Tuple[Any, str]:
    candidates = ([preferred] if preferred else []) + FONT_FALLBACKS
    for c in candidates:
        if c and Path(c).exists():
            try:
                return ImageFont.truetype(c, size), c
            except Exception:
                continue
    return ImageFont.load_default(), "PIL_DEFAULT"


def fit_cover(
    path: Path,
    w: int,
    h: int,
    crop_box: Optional[List[float]] = None,
    darken: float = 0.0,
    cool: bool = False,
    gray: bool = False,
) -> Image.Image:
    im = Image.open(path).convert("RGB")
    if crop_box and len(crop_box) == 4:
        w0, h0 = im.size
        im = im.crop((
            int(w0 * crop_box[0]),
            int(h0 * crop_box[1]),
            int(w0 * crop_box[2]),
            int(h0 * crop_box[3]),
        ))
    ratio = max(w / im.width, h / im.height)
    im = im.resize((max(w, int(round(im.width * ratio))), max(h, int(round(im.height * ratio)))), Image.LANCZOS)
    left = (im.width - w) // 2
    top = (im.height - h) // 2
    im = im.crop((left, top, left + w, top + h))
    if gray:
        im = im.convert("L").convert("RGB")
    if cool:
        im = ImageEnhance.Color(im).enhance(0.28)
        r_, g_, b_ = im.split()
        r_ = r_.point(lambda v: int(v * 0.82))
        g_ = g_.point(lambda v: int(v * 0.94))
        b_ = b_.point(lambda v: min(255, int(v * 1.12)))
        im = Image.merge("RGB", (r_, g_, b_))
    if darken > 0:
        im = ImageEnhance.Brightness(im).enhance(max(0.05, 1.0 - darken))
    return im


def add_vignette(im: Image.Image, top_dark: float = 0.42, bottom_dark: float = 0.60) -> Image.Image:
    w, h = im.size
    ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(ov)
    for yy in range(h):
        alpha = 0
        if top_dark > 0 and yy < h * 0.45:
            alpha = int(255 * top_dark * (1.0 - yy / (h * 0.45)))
        if bottom_dark > 0 and yy > h * 0.50:
            alpha = max(alpha, int(255 * bottom_dark * ((yy - h * 0.50) / (h * 0.50))))
        if alpha > 0:
            dr.line([(0, yy), (w, yy)], fill=(8, 10, 16, min(255, alpha)))
    return Image.alpha_composite(im.convert("RGBA"), ov)


def load_cutout_rgba(path: Path, crop_box: Optional[List[float]]) -> Image.Image:
    with Image.open(path) as source:
        im = source.convert("RGBA")
    if crop_box:
        w, h = im.size
        im = im.crop(tuple(int(ratio * dim) for ratio, dim in zip(crop_box, (w, h, w, h))))
    alpha = im.getchannel("A")
    bbox = alpha.getbbox()
    if not bbox or alpha.getextrema()[0] == 255:
        raise ValueError("人物切图需要保留透明边缘与可见内容")
    return im.crop(bbox)


def paste_cutout(
    canvas: Image.Image,
    cut_im: Image.Image,
    target_h: int,
    center_x: int,
    bottom_y: int,
    white_outline: bool = True,
) -> None:
    ratio = target_h / max(1, cut_im.height)
    nw = max(1, int(round(cut_im.width * ratio)))
    nh = max(1, int(target_h))
    im = cut_im.resize((nw, nh), Image.LANCZOS)
    if white_outline:
        alpha = im.split()[3]
        rim = Image.new("RGBA", (nw + 8, nh + 8), (0, 0, 0, 0))
        white_sil = Image.new("RGBA", (nw, nh), (255, 255, 255, 230))
        for dx, dy in [(-3, 0), (3, 0), (0, -3), (0, 3), (-2, -2), (2, -2), (-2, 2), (2, 2)]:
            rim.paste(white_sil, (4 + dx, 4 + dy), alpha)
        rim.paste(im, (4, 4), im)
        im = rim
        nw, nh = im.size
    canvas.alpha_composite(im, (int(center_x - nw // 2), int(bottom_y - nh)))


def draw_stroked_segments(
    canvas: Image.Image,
    x: int,
    y: int,
    segments: List[Tuple[str, Tuple[int, int, int, int]]],
    font_path: Optional[str],
    size: int,
    stroke_w: int = 8,
    align: str = "left",
    canvas_w: int = 1280,
) -> str:
    font, used_font = resolve_font(font_path, size)
    dr = ImageDraw.Draw(canvas)
    widths = [dr.textbbox((0, 0), txt, font=font)[2] for txt, _ in segments]
    total_w = sum(widths)
    if align == "center":
        x = (canvas_w - total_w) // 2
    elif align == "right":
        x = canvas_w - total_w - x
    cur = x
    for (txt, _), w in zip(segments, widths):
        dr.text((cur + 4, y + 5), txt, font=font, fill=(0, 0, 0, 205), stroke_width=stroke_w + 2, stroke_fill=(0, 0, 0, 205))
        cur += w
    cur = x
    for (txt, col), w in zip(segments, widths):
        dr.text((cur, y), txt, font=font, fill=col, stroke_width=stroke_w, stroke_fill=(12, 10, 14, 255))
        cur += w
    return used_font


def compose(spec: Dict[str, Any], out_override: Optional[str] = None) -> Dict[str, Any]:
    mode = str(spec.get("mode") or "viral_cover")
    w = int(spec.get("width") or 1280)
    h = int(spec.get("height") or 720)
    if w <= 0 or h <= 0 or w * h > 40_000_000:
        raise ValueError("width 和 height 必须为正整数，总像素不超过 4000 万")

    out_path = Path(out_override or spec.get("out_path") or "composed.png")
    meta_path = out_path.with_suffix(out_path.suffix + ".meta.json")
    if out_path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
        raise ValueError("输出扩展名应为 PNG 或 JPEG")
    if out_path.exists() or meta_path.exists():
        raise FileExistsError("请指定新的图片和元数据路径")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    font_pref = spec.get("font_path")
    source_inputs: List[Dict[str, str]] = []
    fonts_used = set()

    bg_cfg = spec.get("background") or {}
    bg_path_str = bg_cfg.get("path")
    if bg_path_str:
        bg_p = Path(bg_path_str)
        if not bg_p.exists():
            raise FileNotFoundError(f"底图不存在: {bg_p}")
        source_inputs.append({"role": "background", "path": str(bg_p), "sha256": sha256_file(bg_p)})
        bg = fit_cover(
            bg_p,
            w,
            h,
            crop_box=bg_cfg.get("crop_box"),
            darken=float(bg_cfg.get("darken", 0.14)),
            cool=bool(bg_cfg.get("cool", False)),
            gray=bool(bg_cfg.get("gray", False)),
        )
    else:
        bg = Image.new("RGB", (w, h), parse_color(bg_cfg.get("fill", "#181C25"))[:3])

    canvas = add_vignette(
        bg,
        top_dark=float(bg_cfg.get("vignette_top", 0.45 if mode != "dialogue_slice" else 0.15)),
        bottom_dark=float(bg_cfg.get("vignette_bottom", 0.52 if mode != "dialogue_slice" else 0.78)),
    )

    if mode == "viral_cover":
        cut_cfg = spec.get("cutout") or {}
        if cut_cfg.get("path"):
            cp = Path(cut_cfg["path"])
            if not cp.exists():
                raise FileNotFoundError(f"人物/角色抠图不存在: {cp}")
            source_inputs.append({"role": "cutout", "path": str(cp), "sha256": sha256_file(cp)})
            if cut_cfg.get("auto_cutout"):
                raise ValueError("请先准备本地透明切图，再运行封面合成")
            cut_im = load_cutout_rgba(cp, cut_cfg.get("crop_box"))
            target_h = int(round(h * float(cut_cfg.get("height_ratio", 0.78))))
            cx = int(round(w * float(cut_cfg.get("center_x_ratio", 0.76))))
            by = int(round(h * float(cut_cfg.get("bottom_y_ratio", 1.01))))
            paste_cutout(canvas, cut_im, target_h, cx, by, white_outline=bool(cut_cfg.get("white_outline", True)))

        for idx, line_cfg in enumerate(spec.get("title_lines") or []):
            sz = int(line_cfg.get("size") or max(28, int(h * 0.10)))
            sw = int(line_cfg.get("stroke_w") or max(4, sz // 8))
            x = int(round(w * float(line_cfg.get("x_ratio", 0.04))))
            y = int(round(h * float(line_cfg.get("y_ratio", 0.08 + idx * 0.16))))
            align = str(line_cfg.get("align") or "left")
            if line_cfg.get("segments"):
                segs = [(str(s["text"]), parse_color(s.get("color"), (255, 255, 255, 255))) for s in line_cfg["segments"]]
            else:
                segs = [(str(line_cfg.get("text", "")), parse_color(line_cfg.get("color"), (255, 218, 68, 255)))]
            uf = draw_stroked_segments(canvas, x, y, segs, line_cfg.get("font_path") or font_pref, sz, sw, align=align, canvas_w=w)
            fonts_used.add(uf)

    elif mode == "dialogue_slice":
        subtitles = spec.get("subtitles") or []
        dr = ImageDraw.Draw(canvas)
        for idx, sub in enumerate(subtitles):
            text = str(sub.get("text") or "")
            style = str(sub.get("style") or "cinematic_bottom")
            sz = int(sub.get("size") or max(24, int(h * 0.055)))
            font, uf = resolve_font(sub.get("font_path") or font_pref, sz)
            fonts_used.add(uf)
            lines = text.split("\n")
            if style == "comic_bubble":
                pad_x, pad_y = 22, 14
                line_boxes = [dr.textbbox((0, 0), ln, font=font) for ln in lines]
                mw = max((b[2] - b[0]) for b in line_boxes) if line_boxes else 100
                lh = int(sz * 1.32)
                bh = lh * len(lines) + pad_y * 2
                bw = mw + pad_x * 2
                bx = int(round(w * float(sub.get("x_ratio", 0.06))))
                by = int(round(h * float(sub.get("y_ratio", 0.65))))
                dr.rounded_rectangle([bx, by, bx + bw, by + bh], radius=16, fill=(255, 255, 255, 242), outline=(224, 36, 60, 255), width=3)
                for li, ln in enumerate(lines):
                    dr.text((bx + pad_x, by + pad_y + li * lh), ln, font=font, fill=(24, 28, 37, 255))
            else:
                lh = int(sz * 1.35)
                base_y = int(round(h * float(sub.get("y_ratio", 0.78))))
                col = parse_color(sub.get("color"), (255, 240, 185, 255))
                for li, ln in enumerate(lines):
                    bb = dr.textbbox((0, 0), ln, font=font)
                    tw = bb[2] - bb[0]
                    sx = (w - tw) // 2
                    sy = base_y + li * lh
                    dr.text((sx + 3, sy + 3), ln, font=font, fill=(0, 0, 0, 235), stroke_width=3, stroke_fill=(0, 0, 0, 235))
                    dr.text((sx, sy), ln, font=font, fill=col, stroke_width=2, stroke_fill=(15, 12, 10, 255))

    elif mode == "collage_grid":
        cards = spec.get("cards") or []
        n = len(cards)
        if not n:
            raise ValueError("拼图模式需要至少一张卡片")
        top_reserve = int(h * 0.24) if spec.get("title_lines") else int(h * 0.06)
        gap = max(14, w // 60)
        card_w = (w - gap * (n + 1)) // n
        card_h = h - top_reserve - gap * 2
        if card_w <= 8 or card_h <= 8:
            raise ValueError("画布尺寸不足以容纳指定的拼图")
        font_tag, uf_tag = resolve_font(font_pref, max(18, card_w // 12))
        fonts_used.add(uf_tag)
        dr = ImageDraw.Draw(canvas)

        for i, card in enumerate(cards):
            cx = gap + i * (card_w + gap)
            cy = top_reserve
            cp_str = card.get("image_path")
            if cp_str:
                cp = Path(cp_str)
                if not cp.exists():
                    raise FileNotFoundError(f"拼图卡片图片不存在: {cp}")
                source_inputs.append({"role": f"card_{i+1}", "path": str(cp), "sha256": sha256_file(cp)})
                c_im = fit_cover(cp, card_w - 8, card_h - 8, crop_box=card.get("crop_box")).convert("RGBA")
                mask = Image.new("L", c_im.size, 0)
                ImageDraw.Draw(mask).rounded_rectangle([0, 0, c_im.width - 1, c_im.height - 1], radius=16, fill=255)
                framed = Image.new("RGBA", (card_w, card_h), (0, 0, 0, 0))
                ImageDraw.Draw(framed).rounded_rectangle([0, 0, card_w - 1, card_h - 1], radius=20, fill=(255, 255, 255, 255))
                framed.paste(c_im, (4, 4), mask)
                canvas.alpha_composite(framed, (cx, cy))
                dr = ImageDraw.Draw(canvas)

            nm = str(card.get("name") or "")
            if nm:
                bb = dr.textbbox((0, 0), nm, font=font_tag)
                tw, th = bb[2] - bb[0], bb[3] - bb[1]
                px = cx + (card_w - tw - 24) // 2
                py = cy + card_h - th - 24
                dr.rounded_rectangle([px, py, px + tw + 24, py + th + 14], radius=9, fill=(224, 36, 60, 240))
                dr.text((px + 12, py + 5), nm, font=font_tag, fill=(255, 255, 255, 255))

        for idx, line_cfg in enumerate(spec.get("title_lines") or []):
            sz = int(line_cfg.get("size") or max(28, int(h * 0.085)))
            sw = int(line_cfg.get("stroke_w") or max(4, sz // 9))
            y = int(round(h * float(line_cfg.get("y_ratio", 0.04 + idx * 0.11))))
            segs = [(str(s["text"]), parse_color(s.get("color"), (255, 255, 255, 255))) for s in line_cfg["segments"]] if line_cfg.get("segments") else [
                (str(line_cfg.get("text", "")), parse_color(line_cfg.get("color"), (255, 218, 68, 255)))
            ]
            uf = draw_stroked_segments(canvas, 0, y, segs, line_cfg.get("font_path") or font_pref, sz, sw, align="center", canvas_w=w)
            fonts_used.add(uf)
    else:
        raise ValueError(f"不支持的合成模式: {mode}")

    g = gcd(w, h)
    with tempfile.TemporaryDirectory(dir=out_path.parent) as directory:
        staged_image = Path(directory, out_path.name)
        if out_path.suffix.lower() in {".jpg", ".jpeg"}:
            canvas.convert("RGB").save(staged_image, quality=92)
        else:
            canvas.save(staged_image)
        meta = {
            "asset_kind": "local_composite_concept",
            "mode": mode,
            "output_file": str(out_path),
            "output_sha256": sha256_file(staged_image),
            "width": w,
            "height": h,
            "aspect_ratio": f"{w // g}:{h // g}",
            "fonts_used": sorted(fonts_used),
            "source_inputs": source_inputs,
        }
        staged_meta = Path(directory, meta_path.name)
        staged_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.link(staged_meta, meta_path)
        try:
            os.link(staged_image, out_path)
        except OSError:
            meta_path.unlink()
            raise
    meta["meta_file"] = str(meta_path)
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description="Workbench Creators - 零成本本地爆款封面与台词切片合成器")
    parser.add_argument("--input", required=True, help="UTF-8 合成规格 JSON")
    parser.add_argument("--out", help="覆盖 JSON 中的 out_path 输出图片路径")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        print(json.dumps({"ok": False, "error": f"规格文件不存在: {in_path}"}, ensure_ascii=False), file=sys.stderr)
        return 2

    spec = json.loads(in_path.read_text(encoding="utf-8-sig"))
    try:
        res = compose(spec, out_override=args.out)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, **res}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
