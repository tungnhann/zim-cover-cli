"""Tạo brand/logo.png mặc định (chữ ZIM ACADEMY) từ font thương hiệu. Người dùng thay file này trong trang Nhận diện."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from app.core import *
f = font_for_cap(BRAND / "fonts/GoogleSans-Bold.ttf", 200); im = Image.new("RGBA", (3000, 400)); d = ImageDraw.Draw(im)
draw_tracked(d, 50, 300, "ZIM ACADEMY", f, .08, "white"); im.crop(im.getbbox()).save(BRAND / "logo.png")
