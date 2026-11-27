#!/usr/bin/env python3
"""
main.py -- make.fun bounty "news-image-20261127" entry.

Renders a single 1024x1024 PNG image ("entry.png") that summarizes the
world's news of 27 November 2026 as a dark navy dashboard: a title bar
plus a 2x3 grid of six story cards, each with a colored accent bar, a
small geometric icon, and two or three short caption lines.

Hard constraints honored by design:
  * Python 3.13, standard library only (just `os`, `struct`, `zlib`).
  * No network access, no third-party packages, no image library.
  * The PNG container (signature + IHDR + IDAT + IEND chunks, each with
    length/type/data/CRC32) and the bitmap font are both hand-rolled
    below instead of relying on any encoder/font library.
  * Deterministic output: no timestamps, no randomness, fixed zlib
    compression level -> running the script twice produces byte
    identical files.
"""
import os
import struct
import zlib

# ---------------------------------------------------------------------------
# Canvas + palette
# ---------------------------------------------------------------------------

WIDTH = 1024
HEIGHT = 1024

BG = (9, 13, 26)            # dark navy background
TITLE_BAR_BG = (14, 19, 38)  # slightly lighter navy for the title bar
CARD_BG = (19, 25, 45)       # card background, lighter than page bg
CARD_BORDER = (34, 42, 68)   # faint card outline
TEXT_WHITE = (238, 242, 250)
TEXT_DIM = (176, 188, 212)

# ---------------------------------------------------------------------------
# 5x7 bitmap font. Each glyph is 7 rows of a 5-char string; '#' = pixel on.
# Covers A-Z, 0-9, space and the punctuation this image needs:
#   .  ,  '  -  :  $  %  /
# ---------------------------------------------------------------------------

FONT = {
    'A': (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    'B': ("####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."),
    'C': (".####", "#....", "#....", "#....", "#....", "#....", ".####"),
    'D': ("####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."),
    'E': ("#####", "#....", "#....", "####.", "#....", "#....", "#####"),
    'F': ("#####", "#....", "#....", "####.", "#....", "#....", "#...."),
    'G': (".####", "#....", "#....", "#.###", "#...#", "#...#", ".####"),
    'H': ("#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    'I': ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "#####"),
    'J': ("..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."),
    'K': ("#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"),
    'L': ("#....", "#....", "#....", "#....", "#....", "#....", "#####"),
    'M': ("#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"),
    'N': ("#...#", "##..#", "#.#.#", "#.#.#", "#..##", "#...#", "#...#"),
    'O': (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    'P': ("####.", "#...#", "#...#", "####.", "#....", "#....", "#...."),
    'Q': (".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"),
    'R': ("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
    'S': (".####", "#....", "#....", ".###.", "....#", "....#", "####."),
    'T': ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."),
    'U': ("#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    'V': ("#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."),
    'W': ("#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"),
    'X': ("#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"),
    'Y': ("#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."),
    'Z': ("#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"),
    '0': (".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."),
    '1': ("..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."),
    '2': (".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"),
    '3': (".###.", "#...#", "....#", "..##.", "....#", "#...#", ".###."),
    '4': ("#...#", "#...#", "#...#", "#####", "....#", "....#", "....#"),
    '5': ("#####", "#....", "#....", "####.", "....#", "#...#", ".###."),
    '6': ("..##.", ".#...", "#....", "####.", "#...#", "#...#", ".###."),
    '7': ("#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."),
    '8': (".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."),
    '9': (".###.", "#...#", "#...#", ".####", "....#", "...#.", ".##.."),
    ' ': (".....", ".....", ".....", ".....", ".....", ".....", "....."),
    '.': (".....", ".....", ".....", ".....", ".....", ".##..", ".##.."),
    ',': (".....", ".....", ".....", ".....", "..#..", "..#..", ".#..."),
    "'": (".#...", ".#...", ".....", ".....", ".....", ".....", "....."),
    '-': (".....", ".....", ".....", ".###.", ".....", ".....", "....."),
    ':': (".....", ".##..", ".##..", ".....", ".##..", ".##..", "....."),
    '$': ("..#..", ".####", "#.#..", ".###.", "..#.#", "####.", "..#.."),
    '%': ("##..#", "##..#", "...#.", "..#..", ".#...", "#..##", "#..##"),
    '/': ("....#", "...#.", "...#.", "..#..", ".#...", ".#...", "#...."),
}

GLYPH_W = 5
GLYPH_H = 7
CHAR_ADVANCE = GLYPH_W + 1  # one pixel of inter-character spacing


# ---------------------------------------------------------------------------
# Raw RGB framebuffer + drawing primitives
# ---------------------------------------------------------------------------

def new_framebuffer(width, height, color):
    return bytearray(bytes(color) * (width * height))


def set_px(fb, x, y, color):
    if 0 <= x < WIDTH and 0 <= y < HEIGHT:
        i = (y * WIDTH + x) * 3
        fb[i] = color[0]
        fb[i + 1] = color[1]
        fb[i + 2] = color[2]


def fill_rect(fb, x0, y0, x1, y1, color):
    x0 = max(0, min(WIDTH, x0))
    x1 = max(0, min(WIDTH, x1))
    y0 = max(0, min(HEIGHT, y0))
    y1 = max(0, min(HEIGHT, y1))
    if x1 <= x0 or y1 <= y0:
        return
    row = bytes(color) * (x1 - x0)
    for y in range(y0, y1):
        i = (y * WIDTH + x0) * 3
        fb[i:i + len(row)] = row


def fill_circle(fb, cx, cy, r, color):
    r2 = r * r
    for y in range(cy - r, cy + r + 1):
        dy = y - cy
        rem = r2 - dy * dy
        if rem < 0:
            continue
        dx = int(rem ** 0.5)
        fill_rect(fb, cx - dx, y, cx + dx + 1, y + 1, color)


def fill_triangle(fb, p0, p1, p2, color):
    xs = [p0[0], p1[0], p2[0]]
    ys = [p0[1], p1[1], p2[1]]
    x0, x1 = max(0, min(xs)), min(WIDTH, max(xs) + 1)
    y0, y1 = max(0, min(ys)), min(HEIGHT, max(ys) + 1)

    def sign(ax, ay, bx, by, cx, cy):
        return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)

    for y in range(y0, y1):
        for x in range(x0, x1):
            d1 = sign(x, y, p0[0], p0[1], p1[0], p1[1])
            d2 = sign(x, y, p1[0], p1[1], p2[0], p2[1])
            d3 = sign(x, y, p2[0], p2[1], p0[0], p0[1])
            has_neg = (d1 < 0) or (d2 < 0) or (d3 < 0)
            has_pos = (d1 > 0) or (d2 > 0) or (d3 > 0)
            if not (has_neg and has_pos):
                set_px(fb, x, y, color)


def draw_char(fb, x, y, ch, scale, color):
    glyph = FONT.get(ch.upper(), FONT[' '])
    for row in range(GLYPH_H):
        line = glyph[row]
        for col in range(GLYPH_W):
            if line[col] == '#':
                fill_rect(fb, x + col * scale, y + row * scale,
                          x + (col + 1) * scale, y + (row + 1) * scale, color)


def draw_text(fb, x, y, text, scale, color):
    cursor = x
    for ch in text:
        draw_char(fb, cursor, y, ch, scale, color)
        cursor += CHAR_ADVANCE * scale
    return cursor


def text_width(text, scale):
    if not text:
        return 0
    return len(text) * CHAR_ADVANCE * scale - scale  # no trailing gap


def max_chars_for_width(width_px, scale):
    return width_px // (CHAR_ADVANCE * scale)


def check_fits(label, text, scale, max_width_px):
    """Verify a caption line's rendered width stays within its box.

    This is the layout safety net called by verify_all_captions_fit()
    before any pixels are drawn: it turns a too-long caption into an
    immediate, descriptive AssertionError instead of silently
    overflowing a card at render time.
    """
    limit = max_chars_for_width(max_width_px, scale)
    if len(text) > limit:
        raise AssertionError(
            f"{label}: {len(text)} chars {text!r} exceeds max {limit} "
            f"chars for width {max_width_px}px at scale {scale}"
        )
    w = text_width(text, scale)
    if w > max_width_px:
        raise AssertionError(
            f"{label}: rendered width {w}px exceeds box width {max_width_px}px"
        )


# ---------------------------------------------------------------------------
# Small geometric icons, drawn inside a (size x size) box at (x0, y0)
# ---------------------------------------------------------------------------

def icon_missile(fb, x0, y0, s, color):
    fill_rect(fb, x0 + s * 2 // 5, y0 + s * 3 // 10, x0 + s * 3 // 5, y0 + s * 9 // 10, color)
    fill_triangle(fb, (x0 + s // 2, y0), (x0 + s * 2 // 5, y0 + s * 3 // 10),
                  (x0 + s * 3 // 5, y0 + s * 3 // 10), color)
    fill_triangle(fb, (x0 + s * 2 // 5, y0 + s * 9 // 10), (x0 + s * 3 // 10, y0 + s),
                  (x0 + s // 2, y0 + s * 8 // 10), color)
    fill_triangle(fb, (x0 + s * 3 // 5, y0 + s * 9 // 10), (x0 + s * 7 // 10, y0 + s),
                  (x0 + s // 2, y0 + s * 8 // 10), color)


def icon_building(fb, x0, y0, s, color):
    fill_rect(fb, x0 + s // 5, y0 + s * 3 // 10, x0 + s * 4 // 5, y0 + s * 9 // 10, color)
    for row in range(2):
        for col in range(2):
            wx = x0 + s // 5 + s // 10 + col * (s * 2 // 5)
            wy = y0 + s * 3 // 10 + s // 10 + row * (s * 3 // 10)
            fill_rect(fb, wx, wy, wx + s // 8, wy + s // 8, BG)
    fill_triangle(fb, (x0 + s // 2, y0), (x0 + s * 3 // 10, y0 + s * 3 // 10 - 2),
                  (x0 + s * 7 // 10, y0 + s * 3 // 10 - 2), color)


def icon_drop(fb, x0, y0, s, color):
    cx, cy, r = x0 + s // 2, y0 + s * 6 // 10, s * 3 // 10
    fill_circle(fb, cx, cy, r, color)
    fill_triangle(fb, (cx, y0 + s // 10), (cx - r, cy - r // 2), (cx + r, cy - r // 2), color)


def icon_ship(fb, x0, y0, s, color):
    fill_rect(fb, x0 + s // 10, y0 + s * 6 // 10, x0 + s * 9 // 10, y0 + s * 8 // 10, color)
    fill_rect(fb, x0 + s * 4 // 10, y0 + s * 35 // 100, x0 + s * 6 // 10, y0 + s * 6 // 10, color)
    fill_rect(fb, x0, y0 + s * 85 // 100, x0 + s * 45 // 100, y0 + s * 92 // 100, color)
    fill_rect(fb, x0 + s * 55 // 100, y0 + s * 85 // 100, x0 + s, y0 + s * 92 // 100, color)


def icon_flag(fb, x0, y0, s, color):
    fill_rect(fb, x0 + s * 15 // 100, y0 + s // 10, x0 + s * 25 // 100, y0 + s * 95 // 100, color)
    fill_triangle(fb, (x0 + s * 25 // 100, y0 + s * 15 // 100),
                  (x0 + s * 85 // 100, y0 + s * 3 // 10),
                  (x0 + s * 25 // 100, y0 + s // 2), color)


def icon_broken_link(fb, x0, y0, s, color):
    r = s * 22 // 100
    cy = y0 + s // 2
    c1x, c2x = x0 + s * 25 // 100, x0 + s * 75 // 100
    fill_circle(fb, c1x, cy, r, color)
    fill_circle(fb, c2x, cy, r, color)
    fill_rect(fb, c1x + r, cy - s * 6 // 100, c1x + r + s * 12 // 100, cy + s * 6 // 100, color)
    fill_rect(fb, c2x - r - s * 12 // 100, cy - s * 6 // 100, c2x - r, cy + s * 6 // 100, color)


# ---------------------------------------------------------------------------
# Story card content -- 27 November 2026 world news
# ---------------------------------------------------------------------------

CARDS = [
    {
        "title": "UKRAINE - RUSSIA",
        "lines": ["ZELENSKYY WARNS OF MISSILE", "STRIKE AFTER CHINA TALKS"],
        "accent": (64, 150, 255),
        "icon": icon_missile,
    },
    {
        "title": "DEADLY KUWAIT ATTACK",
        "lines": ["2 ITALIAN DEFENSE TECHS", "KILLED, KUWAIT BLAMES IRAN"],
        "accent": (255, 99, 71),
        "icon": icon_building,
    },
    {
        "title": "OIL PRICES CLIMB",
        "lines": ["HOUTHI STRIKES HIT TWO", "SAUDI REFINERIES THIS WEEK"],
        "accent": (255, 196, 0),
        "icon": icon_drop,
    },
    {
        "title": "HORMUZ TANKER ATTACK",
        "lines": ["TANKER ATTACKS CONTINUE", "IN STRAIT OF HORMUZ"],
        "accent": (0, 200, 150),
        "icon": icon_ship,
    },
    {
        "title": "TRUMP THANKSGIVING",
        "lines": ["TALKS TO US TROOPS ACROSS", "MIDEAST, STILL WANTS IRAN DEAL"],
        "accent": (255, 140, 0),
        "icon": icon_flag,
    },
    {
        "title": "N.KOREA-RUSSIA RIFT",
        "lines": ["PYONGYANG HALTS MILITARY", "AID OVER SEOUL REMARKS"],
        "accent": (178, 102, 255),
        "icon": icon_broken_link,
    },
]


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

MARGIN = 24
TITLE_H = 128
GRID_TOP = TITLE_H + 12
GRID_BOTTOM = HEIGHT - MARGIN
GRID_LEFT = MARGIN
GRID_RIGHT = WIDTH - MARGIN
GAP = 16
ROWS, COLS = 3, 2

GRID_W = GRID_RIGHT - GRID_LEFT
GRID_H = GRID_BOTTOM - GRID_TOP
CARD_W = (GRID_W - GAP * (COLS - 1)) // COLS
CARD_H = (GRID_H - GAP * (ROWS - 1)) // ROWS

PAD = 16
ACCENT_H = 10
ICON_SIZE = 70
TITLE_SCALE = 3
BODY_SCALE = 2

TEXT_X_OFFSET = PAD + ICON_SIZE + PAD  # where caption text starts, relative to card x
TEXT_WIDTH = CARD_W - TEXT_X_OFFSET - PAD


def card_origin(col, row):
    x = GRID_LEFT + col * (CARD_W + GAP)
    y = GRID_TOP + row * (CARD_H + GAP)
    return x, y


def draw_card(fb, index, spec):
    col, row = index % COLS, index // COLS
    x, y = card_origin(col, row)

    fill_rect(fb, x, y, x + CARD_W, y + CARD_H, CARD_BG)
    fill_rect(fb, x, y, x + CARD_W, y + 1, CARD_BORDER)
    fill_rect(fb, x, y + CARD_H - 1, x + CARD_W, y + CARD_H, CARD_BORDER)
    fill_rect(fb, x, y, x + ACCENT_H // 5, y + CARD_H, CARD_BORDER)
    fill_rect(fb, x, y, x + CARD_W, y + ACCENT_H, spec["accent"])

    icon_x, icon_y = x + PAD, y + ACCENT_H + PAD
    spec["icon"](fb, icon_x, icon_y, ICON_SIZE, spec["accent"])

    text_x = x + TEXT_X_OFFSET
    title_y = y + ACCENT_H + PAD
    draw_text(fb, text_x, title_y, spec["title"], TITLE_SCALE, TEXT_WHITE)

    line_y = title_y + GLYPH_H * TITLE_SCALE + 10
    for line in spec["lines"]:
        draw_text(fb, text_x, line_y, line, BODY_SCALE, TEXT_DIM)
        line_y += GLYPH_H * BODY_SCALE + 8


def verify_all_captions_fit():
    for spec in CARDS:
        check_fits(f'title "{spec["title"]}"', spec["title"], TITLE_SCALE, TEXT_WIDTH)
        for line in spec["lines"]:
            check_fits(f'line "{line}"', line, BODY_SCALE, TEXT_WIDTH)


# ---------------------------------------------------------------------------
# Minimal PNG encoder (signature + IHDR + IDAT + IEND), stdlib only
# ---------------------------------------------------------------------------

def png_chunk(tag, data):
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def encode_png(fb, width, height):
    stride = width * 3
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type 0 (None) for every scanline
        raw.extend(fb[y * stride:(y + 1) * stride])
    compressed = zlib.compress(bytes(raw), 9)

    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        signature
        + png_chunk(b"IHDR", ihdr)
        + png_chunk(b"IDAT", compressed)
        + png_chunk(b"IEND", b"")
    )


# ---------------------------------------------------------------------------
# Compose the full image
# ---------------------------------------------------------------------------

def render():
    verify_all_captions_fit()

    fb = new_framebuffer(WIDTH, HEIGHT, BG)

    # Title bar
    fill_rect(fb, 0, 0, WIDTH, TITLE_H, TITLE_BAR_BG)
    fill_rect(fb, 0, TITLE_H - 3, WIDTH, TITLE_H, (64, 150, 255))

    title_text = "WORLD NEWS"
    title_scale = 7
    tw = text_width(title_text, title_scale)
    draw_text(fb, (WIDTH - tw) // 2, 24, title_text, title_scale, TEXT_WHITE)

    date_text = "27 NOVEMBER 2026"
    date_scale = 3
    dw = text_width(date_text, date_scale)
    draw_text(fb, (WIDTH - dw) // 2, 24 + GLYPH_H * title_scale + 12, date_text,
              date_scale, TEXT_DIM)

    for i, spec in enumerate(CARDS):
        draw_card(fb, i, spec)

    return encode_png(fb, WIDTH, HEIGHT)


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "entry.png")

    png_bytes = render()

    with open(out_path, "wb") as f:
        f.write(png_bytes)

    print(f"Wrote {len(png_bytes)} bytes to {out_path}")


if __name__ == "__main__":
    main()
