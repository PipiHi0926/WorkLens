"""Draws worklens/ui/icon.ico."""
import os

from PIL import Image, ImageDraw

S = 256
u = S / 24
img = Image.new("RGBA", (S * 2, S * 2))
d = ImageDraw.Draw(img)
k = u * 2


def box(x, y, w, h, r, c):
    d.rounded_rectangle((x * k, y * k, (x + w) * k, (y + h) * k), r * k, fill=c)


box(0, 0, 24, 24, 5.5, "#0b5a6b")
for x, y, w, c in ((5, 6, 9, "#fff"), (15.5, 6, 3.5, "#6cc3d5"), (5, 10.5, 4, "#6cc3d5"), (10.5, 10.5, 8.5, "#fff"),
                   (5, 15, 11, "#fff")):
    box(x, y, w, 3, .8, c)
img.resize((S, S), Image.LANCZOS).save(os.path.join(os.path.dirname(__file__), "..", "worklens", "ui", "icon.ico"),
                                       sizes=[(n, n) for n in (16, 20, 24, 32, 48, 64, 256)])
