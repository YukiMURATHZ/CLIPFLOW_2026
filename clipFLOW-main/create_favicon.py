from PIL import Image, ImageDraw
from pathlib import Path

BASE = Path(__file__).parent
OUT = BASE / "clipflow" / "static" / "favicon.ico"

img = Image.new('RGBA', (256, 256), (18, 18, 30, 255))
draw = ImageDraw.Draw(img)
draw.rounded_rectangle([20, 20, 236, 236], radius=40, fill=(124, 92, 255, 255))

# Draw "CF" text centered
try:
    from PIL import ImageFont
    font = ImageFont.truetype("arial.ttf", 100)
except:
    font = ImageFont.load_default()

draw.text((128, 130), "CF", fill=(255, 255, 255, 255), font=font, anchor="mm")

OUT.parent.mkdir(parents=True, exist_ok=True)
img.save(OUT, format='ICO', sizes=[(16,16), (32,32), (48,48), (64,64), (128,128), (256,256)])
print(f'favicon.ico created at {OUT}')