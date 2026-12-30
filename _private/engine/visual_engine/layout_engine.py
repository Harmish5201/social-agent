#!/usr/bin/env python3
"""Responsive Multi-Format Layout Engine (v2.0 Pillow 2x supersampled)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..config_env import FONTS_DIR
from .config_loader import AgentConfig

LAYOUT_VERSION = "layout_engine_v2.0_multiformat"
SCALE = 2


def _hex_to_rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


class LayoutEngine:
    def __init__(self, cfg: AgentConfig) -> None:
        self.cfg = cfg
        self.orange = _hex_to_rgba(cfg.core_orange)
        self.dark = _hex_to_rgba(cfg.core_dark_gray)
        self.orange_soft = _hex_to_rgba("#FFF4E5")
        self.dark_soft = _hex_to_rgba("#EEF1F5")
        self.bg_light = _hex_to_rgba("#F7F8FA")
        self.white = (255, 255, 255, 255)
        self.card_glass_light = (255, 255, 255, 240)
        self.card_glass_dark = _hex_to_rgba(cfg.core_dark_gray, alpha=236)
        self.muted = _hex_to_rgba("#526071")
        self.border = _hex_to_rgba("#D8E0EA")

    def _font(self, size_1x: int, weight: str = "regular") -> ImageFont.FreeTypeFont:
        name_map = {
            "regular": "OpenSans-Regular.ttf",
            "semibold": "OpenSans-SemiBold.ttf",
            "bold": "OpenSans-Bold.ttf",
        }
        return ImageFont.truetype(str(FONTS_DIR / name_map.get(weight, "OpenSans-Regular.ttf")), size=int(size_1x * SCALE))

    def _wrap_text(self, draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w_px: int) -> list[str]:
        words = text.strip().split()
        if not words:
            return []
        lines: list[str] = []
        cur = words[0]
        for w in words[1:]:
            cand = f"{cur} {w}"
            bbox = draw.textbbox((0, 0), cand, font=font)
            if (bbox[2] - bbox[0]) <= max_w_px:
                cur = cand
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        return lines

    def _measure_block_height(
        self, draw: ImageDraw.ImageDraw, text: str, max_w1x: int, size_1x: int, weight: str, line_spacing: float = 1.3
    ) -> int:
        font = self._font(size_1x, weight)
        lines = self._wrap_text(draw, text, font, max_w1x * SCALE)
        return len(lines) * int(size_1x * line_spacing)

    def _draw_text_block(
        self,
        draw: ImageDraw.ImageDraw,
        text: str,
        x1x: int,
        y1x: int,
        max_w1x: int,
        max_h1x: int,
        size_1x: int,
        weight: str,
        color: tuple[int, int, int, int],
        telemetry: dict[str, Any],
        align: str = "left",
        line_spacing: float = 1.28,
        min_size_1x: int = 18,
    ) -> int:
        chosen = size_1x
        floor = min(size_1x, min_size_1x)
        lines: list[str] = []
        line_h = 0
        while chosen >= floor:
            font = self._font(chosen, weight)
            lines = self._wrap_text(draw, text, font, max_w1x * SCALE)
            line_h = int(chosen * line_spacing)
            if len(lines) * line_h <= max_h1x:
                break
            chosen -= 2
        chosen = max(chosen, floor)
        font = self._font(chosen, weight)
        lines = self._wrap_text(draw, text, font, max_w1x * SCALE)
        line_h = int(chosen * line_spacing)
        total_h = len(lines) * line_h
        if total_h > max_h1x:
            telemetry["text_overflow"] = True
            telemetry["overflow_notes"].append(f"Text overflow ({total_h}px > {max_h1x}px): '{text[:40]}...'")
        telemetry["font_sizes_used"].append(chosen)
        cur_y = y1x
        for line in lines:
            bbox = draw.textbbox((0, 0), line, font=font)
            lw1x = (bbox[2] - bbox[0]) / SCALE
            draw_x = int((x1x + (max_w1x - lw1x) / 2) * SCALE) if align == "center" else int(x1x * SCALE)
            draw.text((draw_x, int(cur_y * SCALE)), line, font=font, fill=color)
            telemetry["element_boxes_1x"].append([x1x, cur_y, x1x + max_w1x, cur_y + line_h])
            cur_y += line_h
        return cur_y

    def _draw_vector_arrow(
        self, draw: ImageDraw.ImageDraw, cx: int, cy: int, radius: int, direction: str, color: tuple[int, int, int, int]
    ) -> None:
        shaft = int(radius * 0.48)
        head = int(radius * 0.28)
        w = max(4, int(radius * 0.14)) * SCALE
        y = cy * SCALE
        if direction == "right":
            x0, x1 = (cx - shaft) * SCALE, (cx + shaft) * SCALE
            draw.line([(x0, y), (x1, y)], fill=color, width=w)
            draw.polygon([(x1 + 4 * SCALE, y), (x1 - head * SCALE, y - head * SCALE), (x1 - head * SCALE, y + head * SCALE)], fill=color)
        else:
            x0, x1 = (cx + shaft) * SCALE, (cx - shaft) * SCALE
            draw.line([(x0, y), (x1, y)], fill=color, width=w)
            draw.polygon([(x1 - 4 * SCALE, y), (x1 + head * SCALE, y - head * SCALE), (x1 + head * SCALE, y + head * SCALE)], fill=color)

    def _footer_top(self, height: int, safe: dict[str, int], footer_h: int) -> int:
        return height - safe["bottom"] - footer_h

    def _composite_official_logo(
        self, canvas: Image.Image, width: int, height: int, safe: dict[str, int], footer_h: int, telemetry: dict[str, Any]
    ) -> None:
        logo_path = self.cfg.logo_path
        if not logo_path.is_file():
            telemetry["missing_assets"].append(str(logo_path))
            return
        logo = Image.open(logo_path).convert("RGBA")
        orig_w, orig_h = logo.size
        orig_ratio = orig_w / orig_h

        footer_top = self._footer_top(height, safe, footer_h)
        overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        odraw.rectangle([0, footer_top * SCALE, width * SCALE, height * SCALE], fill=self.white)
        odraw.line([0, footer_top * SCALE, width * SCALE, footer_top * SCALE], fill=self.border, width=2 * SCALE)
        canvas.alpha_composite(overlay)

        max_logo_h = max(48, int(footer_h * 0.76))
        max_logo_w = min(480, width - safe["left"] - safe["right"] - 20)
        sf = min(max_logo_w / orig_w, max_logo_h / orig_h)
        tw, th = round(orig_w * sf), round(orig_h * sf)
        resized = logo.resize((tw * SCALE, th * SCALE), Image.Resampling.LANCZOS)

        lx = (width - tw) // 2
        ly = footer_top + ((height - safe["bottom"] - footer_top) - th) // 2
        canvas.alpha_composite(resized, (lx * SCALE, ly * SCALE))

        telemetry["logo_present"] = True
        telemetry["logo_box_1x"] = [lx, ly, lx + tw, ly + th]
        telemetry["logo_ratio_delta"] = abs((tw / th) - orig_ratio)
        telemetry["source_assets_used"].append(self.cfg.brand_profile["logo"]["asset"])
        telemetry["element_boxes_1x"].append(telemetry["logo_box_1x"])

    def _apply_photo_background(self, canvas: Image.Image, bg_path: Path, width: int, footer_top: int) -> None:
        bg = Image.open(bg_path).convert("RGBA")
        fitted = ImageOps.fit(bg, (width * SCALE, footer_top * SCALE), method=Image.Resampling.LANCZOS)
        canvas.alpha_composite(fitted, (0, 0))

    def _draw_frosted_card(
        self, canvas: Image.Image, box_1x: list[int], radius: int = 24, left_accent: bool = False, dark_card: bool = False
    ) -> None:
        x0, y0, x1, y1 = box_1x
        layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        d.rounded_rectangle([(x0 + 2) * SCALE, (y0 + 6) * SCALE, (x1 + 2) * SCALE, (y1 + 6) * SCALE], radius=radius * SCALE, fill=(15, 23, 42, 48))
        d.rounded_rectangle([x0 * SCALE, y0 * SCALE, x1 * SCALE, y1 * SCALE], radius=radius * SCALE, fill=self.card_glass_dark if dark_card else self.card_glass_light)
        if left_accent:
            d.rounded_rectangle([x0 * SCALE, (y0 + 14) * SCALE, (x0 + 9) * SCALE, (y1 - 14) * SCALE], radius=4 * SCALE, fill=self.orange)
        canvas.alpha_composite(layer)

    def _render_hybrid(
        self,
        canvas: Image.Image,
        brief: dict[str, Any],
        bg_path: Path,
        safe: dict[str, int],
        footer_h: int,
        telemetry: dict[str, Any],
        variant: str,
        adjustments: dict[str, Any],
    ) -> None:
        width, height = brief["format"]["width"], brief["format"]["height"]
        footer_top = self._footer_top(height, safe, footer_h)
        self._apply_photo_background(canvas, bg_path, width, footer_top)

        x = safe["left"]
        w = width - safe["left"] - safe["right"]
        content_h = footer_top - safe["top"]
        is_landscape = width > height

        kicker = (brief.get("knowledge_atom") or "NLP-IMPULS").upper()
        headline = brief["headline"]
        points = list(brief.get("supporting_points") or [brief["core_message"]])
        max_pts = 3 if (is_landscape or adjustments.get("reduce_text_density")) else (4 if height <= 1150 else 5)
        points = points[:max_pts]

        dark_cards = bool(adjustments.get("dark_cards", False))
        card_fg = self.white if dark_cards else self.dark

        # Landscape 16:9: place glass content panel cleanly on left 60% so right photo stays visible
        if is_landscape:
            card_w = int(w * 0.62)
            card_x = x if variant != "bottom_sheet" else (x + w - card_w)
            card_top = safe["top"] + 8
            card_bot = footer_top - 16
            self._draw_frosted_card(canvas, [card_x, card_top, card_x + card_w, card_bot], radius=22, left_accent=True, dark_card=(dark_cards or variant == "minimal_symbolic"))
            fg = self.white if (dark_cards or variant == "minimal_symbolic") else self.dark
            draw = ImageDraw.Draw(canvas)
            cy = self._draw_text_block(draw, kicker, card_x + 28, card_top + 20, card_w - 52, 32, 18, "bold", self.orange, telemetry)
            cy = self._draw_text_block(draw, headline, card_x + 28, cy + 4, card_w - 52, 108, 34, "bold", fg, telemetry)
            cy += 10
            rem_h = max(80, card_bot - cy - 18)
            per_pt = max(44, (rem_h - 8 * max(0, len(points) - 1)) // max(1, len(points)))
            for idx, pt in enumerate(points, 1):
                r = 13
                bx, by = card_x + 28, cy + 3
                draw.ellipse([bx * SCALE, by * SCALE, (bx + r * 2) * SCALE, (by + r * 2) * SCALE], fill=self.orange)
                self._draw_text_block(draw, str(idx), bx, by + 1, r * 2, 24, 18, "bold", self.white, telemetry, align="center")
                cy = self._draw_text_block(draw, pt, card_x + 66, cy, card_w - 92, per_pt, 21, "semibold", fg, telemetry)
                cy += 8
            return

        if variant == "minimal_symbolic":
            grad = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            gd = ImageDraw.Draw(grad)
            scrim_start = int(footer_top * 0.38)
            for py in range(scrim_start * SCALE, footer_top * SCALE):
                ratio = (py - scrim_start * SCALE) / max(1, (footer_top - scrim_start) * SCALE)
                alpha = int(min(232, (ratio ** 1.2) * 238))
                gd.line([(0, py), (width * SCALE, py)], fill=(35, 47, 63, alpha))
            canvas.alpha_composite(grad)
            draw = ImageDraw.Draw(canvas)
            block_h = min(int(content_h * 0.56), 490)
            cur_y = footer_top - block_h - 14
            draw.rounded_rectangle([x * SCALE, cur_y * SCALE, (x + 64) * SCALE, (cur_y + 8) * SCALE], radius=4 * SCALE, fill=self.orange)
            cur_y = self._draw_text_block(draw, kicker, x, cur_y + 18, w, 34, 20, "bold", self.orange, telemetry)
            cur_y = self._draw_text_block(draw, headline, x, cur_y + 6, w, int(block_h * 0.34), 46 if height >= 1300 else 38, "bold", self.white, telemetry)
            cur_y += 10
            pts_show = points[:3]
            rem = max(80, footer_top - cur_y - 18)
            per_pt = max(48, (rem - 10 * max(0, len(pts_show) - 1)) // max(1, len(pts_show)))
            for pt in pts_show:
                cur_y = self._draw_text_block(draw, pt, x, cur_y, w, per_pt, 25 if height >= 1300 else 22, "semibold", self.dark_soft, telemetry)
                cur_y += 8
            return

        if variant == "bottom_sheet":
            card_h = min(int(content_h * 0.60), 680)
            card_top = footer_top - card_h - 22
            self._draw_frosted_card(canvas, [x, card_top, x + w, card_top + card_h], radius=26, left_accent=True, dark_card=dark_cards)
            draw = ImageDraw.Draw(canvas)
            cur_y = self._draw_text_block(draw, kicker, x + 32, card_top + 22, w - 64, 34, 19, "bold", self.orange, telemetry)
            cur_y = self._draw_text_block(draw, headline, x + 32, cur_y + 4, w - 64, int(card_h * 0.28), 42 if height >= 1300 else 34, "bold", card_fg, telemetry)
            cur_y += 12
            rem = max(90, (card_top + card_h) - cur_y - 22)
            per_pt = max(46, (rem - 10 * max(0, len(points) - 1)) // max(1, len(points)))
            for idx, pt in enumerate(points, 1):
                r = 16
                bx, by = x + 32, cur_y + 2
                draw.ellipse([bx * SCALE, by * SCALE, (bx + r * 2) * SCALE, (by + r * 2) * SCALE], fill=self.orange)
                self._draw_text_block(draw, str(idx), bx, by + 2, r * 2, 28, 19, "bold", self.white, telemetry, align="center")
                cur_y = self._draw_text_block(draw, pt, x + 76, cur_y, w - 108, per_pt, 24 if height >= 1300 else 21, "semibold", card_fg, telemetry)
                cur_y += 10
            return

        # Default: editorial_hero (top headline card + bottom points card)
        top_card_h = min(int(content_h * 0.26), 270)
        self._draw_frosted_card(canvas, [x, safe["top"], x + w, safe["top"] + top_card_h], radius=24, dark_card=dark_cards)
        draw = ImageDraw.Draw(canvas)
        cy = self._draw_text_block(draw, kicker, x + 32, safe["top"] + 20, w - 64, 34, 19, "bold", self.orange, telemetry)
        self._draw_text_block(draw, headline, x + 32, cy + 4, w - 64, top_card_h - 68, 44 if height >= 1300 else 36, "bold", card_fg, telemetry)

        bot_card_h = min(int(content_h * 0.42), 450)
        bot_top = footer_top - bot_card_h - 22
        self._draw_frosted_card(canvas, [x, bot_top, x + w, bot_top + bot_card_h], radius=24, left_accent=True, dark_card=dark_cards)
        draw = ImageDraw.Draw(canvas)
        cur_y = bot_top + 24
        pts_show = points[:4]
        rem = max(80, (bot_top + bot_card_h) - cur_y - 20)
        per_pt = max(46, (rem - 10 * max(0, len(pts_show) - 1)) // max(1, len(pts_show)))
        for pt in pts_show:
            dot_r = 6
            dx, dy = x + 34, cur_y + 11
            draw.ellipse([dx * SCALE, dy * SCALE, (dx + dot_r * 2) * SCALE, (dy + dot_r * 2) * SCALE], fill=self.orange)
            cur_y = self._draw_text_block(draw, pt, x + 60, cur_y, w - 92, per_pt, 25 if height >= 1300 else 21, "semibold", card_fg, telemetry)
            cur_y += 10

    def _draw_kicker_and_header(
        self,
        draw: ImageDraw.ImageDraw,
        brief: dict[str, Any],
        width: int,
        height: int,
        x: int,
        y: int,
        w: int,
        telemetry: dict[str, Any],
        dark_header: bool = False,
    ) -> int:
        is_compact = height <= 800
        kicker = (brief.get("knowledge_atom") or "NLP-WISSEN").upper()
        headline = brief["headline"]
        sub_text = (brief.get("subtitle") or "").strip() if "subtitle" in brief else (brief.get("core_message") or "").strip()
        if sub_text.lower() == headline.strip().lower():
            sub_text = ""

        hl_size = 34 if is_compact else (42 if height <= 1150 else 48)
        hl_max_h = 84 if is_compact else 130
        sub_size = 20 if is_compact else 23
        sub_max_h = 56 if is_compact else 92

        if dark_header:
            band_h = (190 if sub_text else 138) if is_compact else (290 if sub_text else 215)
            draw.rectangle([0, 0, width * SCALE, (y + band_h) * SCALE], fill=self.dark)
            draw.rounded_rectangle([x * SCALE, y * SCALE, (x + 56) * SCALE, (y + 7) * SCALE], radius=3 * SCALE, fill=self.orange)
            cur_y = self._draw_text_block(draw, kicker, x, y + 16, w, 32, 18 if is_compact else 20, "bold", self.orange, telemetry)
            cur_y = self._draw_text_block(draw, headline, x, cur_y + 4, w, hl_max_h, hl_size, "bold", self.white, telemetry)
            if sub_text:
                self._draw_text_block(draw, sub_text, x, cur_y + 6, w, sub_max_h, sub_size, "regular", self.dark_soft, telemetry)
            return y + band_h + (16 if is_compact else 26)

        draw.rounded_rectangle([x * SCALE, y * SCALE, (x + 56) * SCALE, (y + 7) * SCALE], radius=3 * SCALE, fill=self.orange)
        cur_y = self._draw_text_block(draw, kicker, x, y + 16, w, 32, 18 if is_compact else 20, "bold", self.orange, telemetry)
        cur_y = self._draw_text_block(draw, headline, x, cur_y + 4, w, hl_max_h, hl_size, "bold", self.dark, telemetry)
        if sub_text:
            cur_y = self._draw_text_block(draw, sub_text, x, cur_y + 6, w, sub_max_h, sub_size, "regular", self.muted, telemetry)
        return cur_y + (14 if is_compact else 22)

    def _render_comparison(
        self, draw: ImageDraw.ImageDraw, brief: dict[str, Any], safe: dict[str, int], footer_h: int, telemetry: dict[str, Any], variant: str
    ) -> None:
        width, height = brief["format"]["width"], brief["format"]["height"]
        footer_top = self._footer_top(height, safe, footer_h)
        x = safe["left"]
        w = width - safe["left"] - safe["right"]
        dark_header = variant == "editorial_split"
        cur_y = self._draw_kicker_and_header(draw, brief, width, height, x, safe["top"], w, telemetry, dark_header=dark_header)

        points = brief.get("supporting_points") or []
        left_raw = points[0] if len(points) > 0 else "Perspektive A"
        right_raw = points[1] if len(points) > 1 else "Perspektive B"
        conclusion = points[2] if len(points) > 2 else brief["core_message"]

        def split_label(item: str, fallback: str) -> tuple[str, str]:
            if ":" in item:
                lbl, body = item.split(":", 1)
                return lbl.strip().upper(), body.strip()
            return fallback, item.strip()

        lt, lb = split_label(left_raw, "OPTION A")
        rt, rb = split_label(right_raw, "OPTION B")

        avail = footer_top - cur_y - 20
        gap = 22
        col_w = (w - gap) // 2
        has_band = avail >= 320
        band_h = min(145, int(avail * 0.26)) if has_band else 0
        card_h = min(430, avail - (band_h + 24 if has_band else 0))

        for cx, title, body, accent, pill_bg, arrow_dir in [
            (x, lt, lb, self.orange, self.orange_soft, "right"),
            (x + col_w + gap, rt, rb, self.dark, self.dark_soft, "left"),
        ]:
            draw.rounded_rectangle([cx * SCALE, cur_y * SCALE, (cx + col_w) * SCALE, (cur_y + card_h) * SCALE], radius=20 * SCALE, fill=self.white, outline=self.border, width=2 * SCALE)
            draw.rounded_rectangle([(cx + 22) * SCALE, (cur_y + 20) * SCALE, (cx + col_w - 22) * SCALE, (cur_y + 28) * SCALE], radius=4 * SCALE, fill=accent)
            ty = cur_y + 42
            if card_h >= 270:
                br = 28
                bx, by = cx + 22, cur_y + 46
                draw.ellipse([bx * SCALE, by * SCALE, (bx + br * 2) * SCALE, (by + br * 2) * SCALE], fill=pill_bg)
                self._draw_vector_arrow(draw, bx + br, by + br, br, arrow_dir, accent)
                ty = by + br * 2 + 16
            ty = self._draw_text_block(draw, title, cx + 22, ty, col_w - 44, 48, 26 if height <= 800 else 30, "bold", accent, telemetry)
            rem = max(60, (cur_y + card_h) - ty - 18)
            self._draw_text_block(draw, body, cx + 22, ty + 8, col_w - 44, rem, 22 if height <= 800 else 27, "semibold", self.dark, telemetry)

        if has_band:
            band_top = cur_y + card_h + 20
            draw.rounded_rectangle(
                [x * SCALE, band_top * SCALE, (x + w) * SCALE, (band_top + band_h) * SCALE],
                radius=18 * SCALE,
                fill=self.dark if not dark_header else self.orange_soft,
                outline=self.orange if dark_header else None,
                width=2 * SCALE,
            )
            draw.rounded_rectangle([(x + 20) * SCALE, (band_top + 20) * SCALE, (x + 28) * SCALE, (band_top + band_h - 20) * SCALE], radius=4 * SCALE, fill=self.orange)
            self._draw_text_block(
                draw, conclusion, x + 48, band_top + 24, w - 72, band_h - 40, 24, "semibold",
                self.white if not dark_header else self.dark, telemetry
            )

    def _render_knowledge_card(
        self, draw: ImageDraw.ImageDraw, brief: dict[str, Any], safe: dict[str, int], footer_h: int, telemetry: dict[str, Any], variant: str, adjustments: dict[str, Any]
    ) -> None:
        width, height = brief["format"]["width"], brief["format"]["height"]
        footer_top = self._footer_top(height, safe, footer_h)
        x = safe["left"]
        w = width - safe["left"] - safe["right"]
        is_evidence = (brief.get("content_type") or "").lower() == "evidence_card" or brief.get("claim_risk") == "high"
        dark_header = (variant == "editorial_split") or (is_evidence and not adjustments.get("calm_style"))
        cur_y = self._draw_kicker_and_header(draw, brief, width, height, x, safe["top"], w, telemetry, dark_header=dark_header)

        points = list(brief.get("supporting_points") or [brief["core_message"]])
        caution_h = 84 if adjustments.get("extra_caution_footer") else 0
        avail_h = max(120, footer_top - cur_y - caution_h - 22)

        # Landscape 16:9 with 2-4 points -> clean side-by-side grid cards
        if width > height and len(points) >= 2:
            pts = points[:4]
            cols = len(pts) if len(pts) <= 3 else 2
            rows = (len(pts) + cols - 1) // cols
            gap = 16
            col_w = (w - gap * (cols - 1)) // cols
            row_h = min(220, (avail_h - gap * (rows - 1)) // rows)
            for idx, pt in enumerate(pts):
                r_idx = idx // cols
                c_idx = idx % cols
                cx = x + c_idx * (col_w + gap)
                cy = cur_y + r_idx * (row_h + gap)
                draw.rounded_rectangle([cx * SCALE, cy * SCALE, (cx + col_w) * SCALE, (cy + row_h) * SCALE], radius=16 * SCALE, fill=self.white, outline=self.border, width=2 * SCALE)
                rad = 18
                bx, by = cx + 18, cy + 18
                draw.ellipse([bx * SCALE, by * SCALE, (bx + rad * 2) * SCALE, (by + rad * 2) * SCALE], fill=self.dark if is_evidence else self.orange)
                self._draw_text_block(draw, str(idx + 1), bx, by + 4, rad * 2, 28, 20, "bold", self.white, telemetry, align="center")
                tx = bx + rad * 2 + 14 if rows > 1 else cx + 18
                ty = cy + 18 if rows > 1 else (by + rad * 2 + 14)
                tw = (col_w - (tx - cx) - 18) if rows > 1 else (col_w - 36)
                th = (row_h - 32) if rows > 1 else (row_h - (ty - cy) - 16)
                self._draw_text_block(draw, pt, tx, ty, tw, max(48, th), 22, "semibold", self.dark, telemetry)
            return

        # Portrait / Square stacked cards
        count = max(1, len(points))
        gap = 16 if height <= 1150 else 22
        item_h = min(165, max(72, (avail_h - gap * (count - 1)) // count))
        for idx, pt in enumerate(points):
            iy = cur_y + idx * (item_h + gap)
            if iy + item_h > footer_top - caution_h - 8:
                break
            draw.rounded_rectangle([x * SCALE, iy * SCALE, (x + w) * SCALE, (iy + item_h) * SCALE], radius=18 * SCALE, fill=self.white, outline=self.border, width=2 * SCALE)
            r = 22 if item_h < 105 else 26
            bx, by = x + 24, iy + (item_h - r * 2) // 2
            draw.ellipse([bx * SCALE, by * SCALE, (bx + r * 2) * SCALE, (by + r * 2) * SCALE], fill=self.dark if is_evidence else self.orange)
            self._draw_text_block(draw, str(idx + 1), bx, by + (6 if r == 22 else 8), r * 2, 34, 22 if r == 22 else 26, "bold", self.white, telemetry, align="center")
            pad_y = max(14, (item_h - 62) // 2)
            self._draw_text_block(draw, pt, x + 24 + r * 2 + 22, iy + pad_y, w - (24 + r * 2 + 44), max(44, item_h - pad_y - 12), 26 if height >= 1300 else 23, "semibold", self.dark, telemetry)

        if adjustments.get("extra_caution_footer"):
            fy = footer_top - caution_h - 10
            draw.rounded_rectangle([x * SCALE, fy * SCALE, (x + w) * SCALE, (fy + caution_h) * SCALE], radius=14 * SCALE, fill=self.orange_soft)
            self._draw_text_block(draw, adjustments["extra_caution_footer"], x + 24, fy + 16, w - 48, caution_h - 24, 20, "semibold", self.dark, telemetry, align="center")

    def render(
        self,
        brief: dict[str, Any],
        renderer: str,
        output_path: Path,
        variant: str = "information_first",
        background_path: Path | None = None,
        extra_source_assets: list[str] | None = None,
        layout_adjustments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ch_cfg = self.cfg.get_channel_config(brief["channel"])
        width, height = int(brief["format"]["width"]), int(brief["format"]["height"])
        safe = ch_cfg["safe_area_px"]
        footer_h = int(ch_cfg.get("footer_height_px", 112))
        adj = layout_adjustments or {}

        canvas = Image.new("RGBA", (width * SCALE, height * SCALE), self.bg_light)
        telemetry: dict[str, Any] = {
            "layout_version": LAYOUT_VERSION,
            "renderer": renderer,
            "variant": variant,
            "canvas_1x": [width, height],
            "safe_area_px": safe,
            "font_sizes_used": [],
            "text_overflow": False,
            "overflow_notes": [],
            "element_boxes_1x": [],
            "logo_present": False,
            "logo_box_1x": None,
            "logo_ratio_delta": 0.0,
            "missing_assets": [],
            "source_assets_used": list(extra_source_assets or []),
        }

        if renderer in {"HYBRID", "AI_IMAGE", "ASSET_COMPOSE"} and background_path and background_path.is_file():
            self._render_hybrid(canvas, brief, background_path, safe, footer_h, telemetry, variant, adj)
        else:
            draw = ImageDraw.Draw(canvas)
            ctype = (brief.get("content_type") or "").lower()
            if ctype == "comparison":
                self._render_comparison(draw, brief, safe, footer_h, telemetry, variant)
            else:
                self._render_knowledge_card(draw, brief, safe, footer_h, telemetry, variant, adj)

        self._composite_official_logo(canvas, width, height, safe, footer_h, telemetry)
        final_img = canvas.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        final_img.save(output_path, format="PNG", optimize=True)
        return telemetry
