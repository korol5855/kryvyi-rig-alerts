from pathlib import Path
from PIL import Image

root = Path(__file__).resolve().parents[1]
source = root / "assets" / "logo.png"
image = Image.open(source).convert("RGBA")

if image.width != image.height:
    side = max(image.size)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.alpha_composite(image, ((side - image.width) // 2, (side - image.height) // 2))
    image = canvas

for size in (192, 512):
    output = root / "assets" / f"pwa-icon-{size}.png"
    image.resize((size, size), Image.Resampling.LANCZOS).save(output, format="PNG", optimize=True)
    with Image.open(output) as check:
        if check.size != (size, size) or check.format != "PNG":
            raise RuntimeError(f"Invalid generated icon: {output}")
    print(f"Generated {output.relative_to(root)} ({size}x{size})")
