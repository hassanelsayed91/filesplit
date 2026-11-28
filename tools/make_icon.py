from __future__ import annotations
from pathlib import Path
from PIL import Image, ImageDraw

AMBER = (245, 158, 11)
AMBER_DARK = (180, 83, 9)
WHITE = (255, 255, 255)
GREY = (254, 226, 165)

def draw(size):
    scale = 8
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=AMBER)
    d.rounded_rectangle([int(s * 0.035)] * 2 + [s - int(s * 0.035)] * 2,
                        radius=int(s * 0.19), outline=AMBER_DARK, width=int(s * 0.012))
    # three stacked slices with a cut line
    d.rectangle([int(s*0.22), int(s*0.26), int(s*0.78), int(s*0.40)], fill=WHITE)
    d.rectangle([int(s*0.22), int(s*0.44), int(s*0.78), int(s*0.58)], fill=GREY)
    d.rectangle([int(s*0.22), int(s*0.62), int(s*0.78), int(s*0.76)], fill=GREY)
    # vertical cut marks
    for y in (0.33, 0.51, 0.69):
        d.rectangle([int(s*0.46), int(s*(y-0.03)), int(s*0.54), int(s*(y+0.03))], fill=AMBER_DARK)
    return img.resize((size, size), Image.LANCZOS)

def main():
    root = Path(__file__).resolve().parent.parent
    assets = root / "assets"
    assets.mkdir(exist_ok=True)
    master = draw(1024)
    master.save(assets / "filesplit.ico", sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
    (root / "docs").mkdir(exist_ok=True)
    master.resize((256,256), Image.LANCZOS).save(root / "docs" / "icon.png")
    print("icon written")

if __name__ == "__main__":
    main()
