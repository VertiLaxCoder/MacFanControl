"""Generate the application icon at installer/app.ico (multi-resolution).

Run once before building the installer:
    python make_icon.py

Produces a clean dark-blue rounded-square icon with three white fan blades
and a blue center hub. Multi-res ICO embeds 16, 32, 48, 64, 128, 256 sizes.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent / "installer" / "app.ico"
SIZE = 512  # working resolution; ICO is downsampled from this


# ---------------------------------------------------------------------------

def _blade(size: int, color: tuple[int, int, int, int]) -> Image.Image:
    """A single blade pointing 'up' (12 o'clock), centered in a size x size canvas."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = size / 2
    # Tear-drop blade: a wide rounded shape going from the hub up to ~38% radius.
    blade_w = size * 0.20
    top_y    = size * 0.10
    bottom_y = size * 0.50
    d.rounded_rectangle(
        [cx - blade_w / 2, top_y, cx + blade_w / 2, bottom_y],
        radius=blade_w / 2,
        fill=color,
    )
    # Slight curve illusion: a soft offset highlight on one side.
    hi = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hi)
    hd.rounded_rectangle(
        [cx - blade_w / 2 + 3, top_y + 4, cx, bottom_y - 4],
        radius=blade_w / 2,
        fill=(255, 255, 255, 60),
    )
    hi = hi.filter(ImageFilter.GaussianBlur(2))
    img = Image.alpha_composite(img, hi)
    return img


def _vertical_gradient(size: int, top: tuple[int, int, int], bot: tuple[int, int, int]) -> Image.Image:
    grad = Image.new("RGB", (1, size))
    for y in range(size):
        t = y / max(size - 1, 1)
        grad.putpixel(
            (0, y),
            (
                int(top[0] + (bot[0] - top[0]) * t),
                int(top[1] + (bot[1] - top[1]) * t),
                int(top[2] + (bot[2] - top[2]) * t),
            ),
        )
    return grad.resize((size, size)).convert("RGBA")


def make() -> Image.Image:
    # Background: rounded square with a vertical gradient.
    radius = SIZE // 6
    grad = _vertical_gradient(SIZE, (28, 38, 78), (12, 18, 40))

    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, SIZE - 1, SIZE - 1], radius=radius, fill=255
    )

    base = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    base.paste(grad, (0, 0), mask)

    # Subtle inner glow / accent border
    border = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(border).rounded_rectangle(
        [2, 2, SIZE - 3, SIZE - 3],
        radius=radius - 2,
        outline=(94, 160, 255, 80),
        width=4,
    )
    base = Image.alpha_composite(base, border)

    # Three fan blades, 120° apart, with soft shadow underneath
    blade_color = (242, 246, 255, 255)
    blades_layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    shadow_layer = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))

    for i in range(3):
        b = _blade(SIZE, blade_color).rotate(i * 120, resample=Image.BICUBIC)
        s = _blade(SIZE, (0, 0, 0, 90)).rotate(i * 120, resample=Image.BICUBIC)
        s = s.filter(ImageFilter.GaussianBlur(6))
        shadow_layer = Image.alpha_composite(shadow_layer, s)
        blades_layer = Image.alpha_composite(blades_layer, b)

    base = Image.alpha_composite(base, shadow_layer)
    base = Image.alpha_composite(base, blades_layer)

    # Center hub (blue)
    cx = cy = SIZE // 2
    hub_r = int(SIZE * 0.075)
    hub = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hub)
    hd.ellipse([cx - hub_r - 6, cy - hub_r - 6, cx + hub_r + 6, cy + hub_r + 6],
               fill=(20, 30, 60, 255))
    hd.ellipse([cx - hub_r, cy - hub_r, cx + hub_r, cy + hub_r],
               fill=(94, 160, 255, 255))
    base = Image.alpha_composite(base, hub)

    return base


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    img = make()
    sizes = [(s, s) for s in (256, 128, 64, 48, 32, 16)]
    img.save(OUT, format="ICO", sizes=sizes)
    # Also emit a PNG preview for the README / installer banner.
    (OUT.parent / "app.png").write_bytes(b"")  # placeholder so tools detect file
    img.resize((256, 256), Image.LANCZOS).save(OUT.parent / "app.png", format="PNG")
    print(f"wrote {OUT} ({OUT.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
