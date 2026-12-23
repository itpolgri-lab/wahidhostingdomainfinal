"""
Modul Corak Motif Tema untuk Wahid VPS WinHost.
Menyediakan 6 motif corak (Batik Kawung, Grid Blueprint, Dot Matrix, Hexagon, Waves, Polos)
yang dapat dirender ke Pillow Image untuk CustomTkinter dan ke SVG / CSS untuk Gateway Web Portal.
"""
import math
from typing import List, Dict, Tuple
from PIL import Image, ImageDraw

DAFTAR_CORAK: List[Dict[str, str]] = [
    {
        "id": "batik",
        "nama": "Batik Kawung Nusantara",
        "icon": "🏛",
        "sub": "Motif klasik etnik Indonesia yang berwibawa dan profesional",
    },
    {
        "id": "grid",
        "nama": "Grid Blueprint Modern",
        "icon": "📐",
        "sub": "Garis kisi-kisi teknis minimalis ala cetak biru arsitektur",
    },
    {
        "id": "dots",
        "nama": "Dot Matrix Halus",
        "icon": "⠶",
        "sub": "Titik-titik mikro kontemporer yang bersih dan elegan",
    },
    {
        "id": "geometric",
        "nama": "Hexagon Isometrik",
        "icon": "⬡",
        "sub": "Poligon sarang lebah geometris sains & teknologi",
    },
    {
        "id": "waves",
        "nama": "Gelombang Kontur Topografi",
        "icon": "〰",
        "sub": "Garis kontur topografi organik dan dinamis",
    },
    {
        "id": "polos",
        "nama": "Minimalis Polos",
        "icon": "◻",
        "sub": "Latar datar bersih standar tanpa pola/tekstur",
    },
]

CORAK_BY_ID = {c["id"]: c for c in DAFTAR_CORAK}


def get_corak_colors(is_dark: bool = True) -> Tuple[Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int]]:
    """Mengembalikan (bg_rgb, line_rgb, accent_rgb) untuk rendering motif."""
    if is_dark:
        bg = (10, 17, 32)          # #0A1120 dark navy (sesuai COL['bg'])
        line = (59, 130, 246)      # #3B82F6 blue lines
        accent = (96, 165, 250)    # bright accent
    else:
        bg = (242, 245, 250)       # #F2F5FA soft light blue/gray (sesuai COL['bg'])
        line = (145, 175, 220)     # slate-blue lines jelas
        accent = (37, 99, 235)     # #2563EB accent
    return bg, line, accent


def generate_pattern_image(corak_id: str, width: int = 240, height: int = 100, is_dark: bool = True) -> Image.Image:
    """Membuat Pillow Image berpola seamless sesuai corak_id dan mode gelap/terang."""
    width = max(20, width)
    height = max(20, height)
    bg_rgb, line_rgb, accent_rgb = get_corak_colors(is_dark)

    img = Image.new("RGBA", (width, height), bg_rgb + (255,))
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    alpha_line = 85 if is_dark else 95
    alpha_strong = 150 if is_dark else 165
    col_line = line_rgb + (alpha_line,)
    col_strong = accent_rgb + (alpha_strong,)

    if corak_id == "batik":
        step = 32
        r = 16
        for y in range(-step, height + step, step):
            for x in range(-step, width + step, step):
                draw.arc((x - r, y - r, x + r, y + r), 0, 360, fill=col_line, width=1)
                draw.arc((x, y - r, x + 2 * r, y + r), 0, 360, fill=col_line, width=1)
                draw.arc((x - r, y, x + r, y + 2 * r), 0, 360, fill=col_line, width=1)
                draw.arc((x, y, x + 2 * r, y + 2 * r), 0, 360, fill=col_line, width=1)
                draw.ellipse((x + r - 2, y + r - 2, x + r + 2, y + r + 2), fill=col_strong)

    elif corak_id == "grid":
        step = 16
        for x in range(0, width, step):
            is_major = (x % (step * 4) == 0)
            c = col_strong if is_major else col_line
            w = 2 if is_major else 1
            draw.line([(x, 0), (x, height)], fill=c, width=w)
        for y in range(0, height, step):
            is_major = (y % (step * 4) == 0)
            c = col_strong if is_major else col_line
            w = 2 if is_major else 1
            draw.line([(0, y), (width, y)], fill=c, width=w)

    elif corak_id == "dots":
        step = 14
        r = 1.5
        for y in range(step // 2, height, step):
            for x in range(step // 2, width, step):
                draw.ellipse((x - r, y - r, x + r, y + r), fill=col_strong)

    elif corak_id == "geometric":
        size = 18
        h_spacing = size * math.sqrt(3)
        v_spacing = size * 1.5
        rows = int(height / v_spacing) + 2
        cols = int(width / h_spacing) + 2
        for row in range(-1, rows):
            for col in range(-1, cols):
                cx = col * h_spacing + ((row % 2) * (h_spacing / 2))
                cy = row * v_spacing
                points = []
                for i in range(6):
                    angle_deg = 60 * i - 30
                    angle_rad = math.radians(angle_deg)
                    points.append((cx + size * math.cos(angle_rad), cy + size * math.sin(angle_rad)))
                draw.polygon(points, outline=col_line)
                draw.ellipse((cx - 1.5, cy - 1.5, cx + 1.5, cy + 1.5), fill=col_strong)

    elif corak_id == "waves":
        step_y = 14
        for y0 in range(-10, height + 20, step_y):
            pts = []
            for x in range(0, width + 4, 4):
                y = y0 + 6 * math.sin((x / 36.0) + (y0 * 0.15)) + 3 * math.cos(x / 18.0)
                pts.append((x, y))
            draw.line(pts, fill=col_line, width=1)

    elif corak_id == "polos":
        draw.ellipse((-width // 2, -height // 2, width, height), fill=accent_rgb + (20 if is_dark else 25,))

    img = Image.alpha_composite(img, overlay)
    return img


def generate_wallpaper_image(corak_id: str, width: int = 1600, height: int = 1000, is_dark: bool = True) -> Image.Image:
    """Membuat wallpaper latar belakang layar penuh dengan corak tema yang berulang secara seamless."""
    width = max(64, width)
    height = max(64, height)
    if corak_id == "polos":
        bg_rgb, _, accent_rgb = get_corak_colors(is_dark)
        img = Image.new("RGBA", (width, height), bg_rgb + (255,))
        return img

    tile_size = 256
    tile = generate_pattern_image(corak_id, tile_size, tile_size, is_dark=is_dark)

    wallpaper = Image.new("RGBA", (width, height))
    for y in range(0, height, tile_size):
        for x in range(0, width, tile_size):
            wallpaper.paste(tile, (x, y))
    return wallpaper


def get_gateway_css_patterns() -> str:
    """CSS rules SVG patterns untuk Gateway Web Portal."""
    return """
/* --- Corak Tema Wahid VPS WinHost --- */
body {
    position: relative;
    min-height: 100vh;
}
body::before {
    content: "";
    position: fixed;
    inset: 0;
    pointer-events: none;
    z-index: 0;
    opacity: 0.85;
}
.container {
    position: relative;
    z-index: 1;
}

/* 1. Batik Kawung Nusantara */
body[data-corak="batik"]::before {
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='44' height='44' viewBox='0 0 44 44'%3E%3Cpath d='M0 22 Q11 11 22 0 Q33 11 44 22 Q33 33 22 44 Q11 33 0 22 Z' fill='none' stroke='%233b82f6' stroke-width='1' opacity='0.18'/%3E%3Cpath d='M22 0 Q11 11 0 22 Q11 33 22 44 Q33 33 44 22 Q33 11 22 0 Z' fill='none' stroke='%233b82f6' stroke-width='1' opacity='0.18'/%3E%3Ccircle cx='22' cy='22' r='2.5' fill='%2360a5fa' opacity='0.25'/%3E%3C/svg%3E");
    background-size: 34px 34px;
}

/* 2. Grid Blueprint Modern */
body[data-corak="grid"]::before {
    background-image:
        linear-gradient(to right, rgba(59, 130, 246, 0.15) 1px, transparent 1px),
        linear-gradient(to bottom, rgba(59, 130, 246, 0.15) 1px, transparent 1px),
        linear-gradient(to right, rgba(96, 165, 250, 0.22) 1px, transparent 1px),
        linear-gradient(to bottom, rgba(96, 165, 250, 0.22) 1px, transparent 1px);
    background-size: 24px 24px, 24px 24px, 96px 96px, 96px 96px;
}

/* 3. Dot Matrix Halus */
body[data-corak="dots"]::before {
    background-image: radial-gradient(circle, rgba(96, 165, 250, 0.28) 1.5px, transparent 1.5px);
    background-size: 18px 18px;
}

/* 4. Hexagon Isometrik */
body[data-corak="geometric"]::before {
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='28' height='48.5' viewBox='0 0 28 48.5'%3E%3Cpath d='M14 0 L28 8.08 L28 24.25 L14 32.33 L0 24.25 L0 8.08 Z M14 48.5 L28 40.42 L28 24.25 M0 24.25 L0 40.42 L14 48.5' fill='none' stroke='%233b82f6' stroke-width='1' opacity='0.2'/%3E%3C/svg%3E");
    background-size: 28px 48.5px;
}

/* 5. Gelombang Kontur Topografi */
body[data-corak="waves"]::before {
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='60' height='30' viewBox='0 0 60 30'%3E%3Cpath d='M0 15 Q15 0 30 15 T60 15 M0 30 Q15 15 30 30 T60 30 M0 0 Q15 -15 30 0 T60 0' fill='none' stroke='%233b82f6' stroke-width='1' opacity='0.18'/%3E%3C/svg%3E");
    background-size: 48px 24px;
}

/* 6. Minimalis Polos */
body[data-corak="polos"]::before {
    background: none;
}
"""
