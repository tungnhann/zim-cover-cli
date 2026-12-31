"""Phần tất định: đọc brand.json, dựng bìa, tách nền, sửa cục bộ, kiểm tra chất lượng. Không gọi AI."""
import os, json, pathlib, colorsys, threading, re
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = pathlib.Path(__file__).resolve().parent.parent
BRAND = pathlib.Path(os.getenv("BRAND_DIR", ROOT / "brand"))
U = 800  # mọi toạ độ bố cục tính theo bề ngang 800 đơn vị (bằng bìa gốc trên zim.vn)
LINES = ["title", "sub1", "sub2", "issue"]

def brand(): return json.loads((BRAND / "brand.json").read_text("utf8"))
def theme(b, tid): return next((t for t in b["themes"] if t["id"] == tid), b["themes"][0])
def rgb(h): return tuple(int(h[i:i+2], 16) for i in (1, 3, 5))
def hue(h): return colorsys.rgb_to_hsv(*[v / 255 for v in rgb(h)])[0] * 360
def hue_gap(a, b): d = abs(a - b) % 360; return min(d, 360 - d)

# ---------- hình minh hoạ ----------
def key_for(t):
    """Màu phông để tách nền: tránh trùng tông của hình."""
    h = hue(t["from"])
    return (0, 255, 0) if h > 215 or h < 15 else (255, 0, 255)

def cutout(im, key):
    """Tách phông trơn. Mỗi điểm ảnh coi là hoà trộn giữa phông và vật, khử ám màu ở viền."""
    a = np.asarray(im.convert("RGB")).astype(np.float32)
    edge = np.concatenate([a[:4].reshape(-1, 3), a[-4:].reshape(-1, 3), a[:, :4].reshape(-1, 3), a[:, -4:].reshape(-1, 3)])
    bg = np.median(edge, 0)
    if key == (0, 255, 0): spill = lambda x: x[..., 1] - np.maximum(x[..., 0], x[..., 2])
    else: spill = lambda x: np.minimum(x[..., 0], x[..., 2]) - x[..., 1]
    full = float(spill(bg))
    if full < 90: raise ValueError("Ảnh AI không có phông trơn đúng màu nên không tách nền được")
    amount = np.clip(spill(a) / full, 0, 1)
    alpha = 1 - np.clip((amount - .12) / .70, 0, 1)
    # Chỉ xử lý dải viền sát phông. Bên trong vật giữ nguyên màu gốc, để cỏ cây xanh lá không bị coi là phông.
    near = np.asarray(Image.fromarray(((amount > .82) * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(9))) > 0
    if key != (0, 255, 0): near |= amount > .2  # phông hồng không bao giờ là màu thật của vật, nên khử cả trong khe hẹp
    alpha = np.where(near, alpha, 1); amount = np.where(near, amount, 0)
    m = np.clip(amount, 0, .97)[..., None]
    col = np.clip((a - bg * m) / (1 - m), 0, 255)
    return Image.fromarray(np.dstack([col, alpha * 255]).astype(np.uint8), "RGBA")

def on_key(art, key):
    b = Image.new("RGBA", art.size, key + (255,)); b.alpha_composite(art); return b.convert("RGB")

def object_mask(art, box, thr=12):
    """Tìm hình dáng vật trong khung người dùng khoanh: màu nằm trên viền khung là nền, mảng lớn nhất khác các màu đó là vật."""
    import cv2
    x0, y0, x1, y1 = box; bg = Image.new("RGBA", art.size, (128, 128, 128, 255)); bg.alpha_composite(art)
    r = cv2.cvtColor(np.asarray(bg.convert("RGB")).astype(np.float32) / 255, cv2.COLOR_RGB2LAB)[y0:y1, x0:x1]; t = max(2, round(.06 * min(r.shape[:2]))); cv2.setRNGSeed(1)
    ring = np.concatenate([r[:t].reshape(-1, 3), r[-t:].reshape(-1, 3), r[:, :t].reshape(-1, 3), r[:, -t:].reshape(-1, 3)])
    cen = cv2.kmeans(ring, 8, None, (3, 30, .5), 3, cv2.KMEANS_PP_CENTERS)[2]
    f = (np.min(np.linalg.norm((r[:, :, None] - cen[None, None]) * np.array([.6, 1, 1]), axis=3), 2) > thr).astype(np.uint8)
    q = max(3, round(.08 * min(f.shape))) | 1; f = cv2.morphologyEx(f, cv2.MORPH_CLOSE, np.ones((q, q), np.uint8)); n, lab, st, _ = cv2.connectedComponentsWithStats(f)
    out = np.zeros(art.size[::-1], np.uint8)
    if n < 2 or st[1:, 4].max() < .04 * f.size: out[y0:y1, x0:x1] = 1; return out  # không tách được: coi cả khung là vật
    f = (lab == 1 + np.argmax(st[1:, 4])).astype(np.uint8); cs = cv2.findContours(f, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    f = cv2.dilate(cv2.drawContours(np.zeros_like(f), cs, -1, 1, -1), np.ones((3, 3), np.uint8), iterations=2); out[y0:y1, x0:x1] = f; return out

def object_slot(mask, box):
    """Chỗ đặt vật mới: cỡ và chân của vật cũ, rộng hơn 20% để che vết xoá, không vượt khung."""
    yy, xx = np.where(mask); x0, x1, y0, y1 = xx.min(), xx.max() + 1, yy.min(), yy.max() + 1; w, h = (x1 - x0) * .1, (y1 - y0) * .2
    return [int(max(box[0], x0 - w)), int(max(box[1], y0 - h)), int(min(box[2], x1 + w)), int(min(box[3], y1 + 2))]

def erase(art, mask):
    """Xoá vật rồi lấp bằng bề mặt xung quanh. Chỉ ghi vào điểm ảnh thuộc mask."""
    import cv2
    a = np.asarray(art).copy(); hole = ((mask > 0) | (a[..., 3] < 200)).astype(np.uint8)
    col = cv2.inpaint(a[..., :3].copy(), hole, 5, cv2.INPAINT_TELEA); al = cv2.inpaint(a[..., 3].copy(), mask, 5, cv2.INPAINT_TELEA)
    a[mask > 0] = np.dstack([col, al])[mask > 0]; return Image.fromarray(a, "RGBA")

def place(art, obj, box):
    """Đặt vật mới vào khung, chân vật chạm đáy khung, có bóng tiếp xúc nhẹ. Không vẽ gì ngoài khung."""
    x0, y0, x1, y1 = box; o = obj.crop(obj.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox()); s = min((x1 - x0 - 2) / o.width, (y1 - y0 - 2) / o.height)
    o = o.resize((max(1, round(o.width * s)), max(1, round(o.height * s))), Image.LANCZOS); px, py = (x0 + x1 - o.width) // 2, y1 - 1 - o.height
    sh = Image.new("L", art.size); ImageDraw.Draw(sh).ellipse([px + o.width * .04, y1 - o.height * .30, px + o.width * .96, y1 - 1], fill=80); sh = np.asarray(sh.filter(ImageFilter.GaussianBlur(2.5))).astype(float) / 255
    a = np.asarray(art).astype(float).copy(); k = np.zeros(sh.shape); k[y0:y1, x0:x1] = 1; a[..., :3] *= (1 - sh * k)[..., None]
    out = Image.fromarray(a.round().astype(np.uint8), "RGBA"); lay = Image.new("RGBA", art.size); lay.paste(o, (px, py)); out.alpha_composite(lay)
    r = np.asarray(art).copy(); r[y0:y1, x0:x1] = np.asarray(out)[y0:y1, x0:x1]; return Image.fromarray(r, "RGBA")

def default_art_layout(art):
    """Khối hình nằm nửa dưới, lệch phải, như bìa ZIM."""
    x0, y0, x1, y1 = art.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox() or (0, 0, *art.size)
    bw, bh = x1 - x0, y1 - y0
    s = min(690 / bw, 515 / bh)  # chừa khoảng thở dưới dòng kỳ sách
    return {"x": round(790 - s * x1 if s * bw > 600 else 450 - s * (x0 + x1) / 2, 1), "y": round(1085 - s * y1, 1), "w": round(s * art.width, 1)}

def clamp_layout(b, lay):
    L = b["layout"]["limits"]; c = lambda v, r: max(r[0], min(r[1], float(v)))
    t, a = lay["text"], lay["art"]
    w = c(a["w"], [L["art_w"][0], L["art_w"][1] * 1.6])
    return {"text": {"x": c(t["x"], L["text_x"]), "y": c(t["y"], L["text_y"]), "scale": c(t["scale"], L["text_scale"])},
            "art": {"x": c(a["x"], [-w * .5, 800 - w * .3]), "y": c(a["y"], [0, 1131 - w * .3]), "w": w}}

# ---------- ghép mảng ----------
def split_sheet(art, min_share=.006):
    """Tách tờ mảng thành từng file, mảng lớn nhất đứng đầu."""
    import cv2
    a = np.asarray(art); n, lab, st, _ = cv2.connectedComponentsWithStats((a[..., 3] > 40).astype(np.uint8)); out = []
    for i in sorted(range(1, n), key=lambda i: -st[i, 4]):
        x, y, w, h, ar = st[i]
        if ar < min_share * a.shape[0] * a.shape[1]: continue
        q = a.copy(); q[lab != i] = 0; out.append(Image.fromarray(q, "RGBA").crop((x, y, x + w, y + h)))
    return out

def _masks(parts, imgs, W=400):
    """Mặt nạ thu nhỏ của từng mảng trên khung 800 đơn vị, dùng để tính va chạm."""
    k = W / U; H = round(1131 * k); out = []
    for p in parts:
        im = imgs[p["file"]].getchannel("A"); w = max(2, round(p["w"] * k)); m = Image.new("L", (W, H)); im = im.resize((w, max(2, round(w * im.height / im.width))))
        m.paste(im, (round(p["x"] * k - im.width / 2), round(p["y"] * k - im.height / 2))); out.append(np.asarray(m) > 60)
    return out

def tidy(parts, imgs):
    """Sửa cách xếp AI gợi ý: mảng lơ lửng được kéo lại cho chạm khối chính, rồi canh cả khối vào vùng hình của bìa."""
    parts = [dict(p) for p in parts]; ms = _masks(parts, imgs)
    if not parts: return parts
    main = max(range(len(parts)), key=lambda i: ms[i].sum()); done = {main}; union = ms[main].copy()
    dist = lambda i: (parts[i]["x"] - parts[main]["x"]) ** 2 + (parts[i]["y"] - parts[main]["y"]) ** 2
    for i in sorted((i for i in range(len(parts)) if i != main), key=dist):
        for _ in range(80):
            m = _masks([parts[i]], imgs)[0]
            if (m & union).sum() >= .05 * max(1, m.sum()): break
            yy, xx = np.where(union); cx, cy = parts[i]["x"] / 2, parts[i]["y"] / 2; j = np.argmin((xx - cx) ** 2 + (yy - cy) ** 2); dx, dy = xx[j] - cx, yy[j] - cy; L = max(1, (dx * dx + dy * dy) ** .5)
            parts[i]["x"] += dx / L * 10; parts[i]["y"] += dy / L * 10
        union |= _masks([parts[i]], imgs)[0]
    b = [min(p["x"] - p["w"] / 2 for p in parts), min(p["y"] - p["w"] / 2 * imgs[p["file"]].height / imgs[p["file"]].width for p in parts), max(p["x"] + p["w"] / 2 for p in parts), max(p["y"] + p["w"] / 2 * imgs[p["file"]].height / imgs[p["file"]].width for p in parts)]
    s = min(690 / (b[2] - b[0]), 500 / (b[3] - b[1])); w = (b[2] - b[0]) * s; ox = 790 - w if w > 600 else 450 - w / 2; oy = 1085 - (b[3] - b[1]) * s
    for p in parts: p.update(x=round(ox + (p["x"] - b[0]) * s, 1), y=round(oy + (p["y"] - b[1]) * s, 1), w=round(p["w"] * s, 1))
    return parts

def joined(parts, imgs):
    """Tỉ lệ diện tích nằm trong khối liền lớn nhất."""
    import cv2
    u = np.any(_masks(parts, imgs), 0).astype(np.uint8); n, _, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(u, np.ones((3, 3), np.uint8))); return float(st[1:, 4].max() / st[1:, 4].sum()) if n > 1 else 0.

def compose(parts, imgs, W, H):
    """Xếp các mảng theo thứ tự dưới lên trên. Mỗi mảng đổ bóng nhẹ lên các mảng nằm dưới nó."""
    s = W / U; cv = Image.new("RGBA", (W, H))
    for p in parts:
        im = imgs[p["file"]]; w = max(2, round(p["w"] * s)); im = im.resize((w, max(2, round(w * im.height / im.width))), Image.LANCZOS); pos = (round(p["x"] * s - im.width / 2), round(p["y"] * s - im.height / 2))
        sh = Image.new("L", (W, H)); sh.paste(im.getchannel("A"), (pos[0] - round(5 * s), pos[1] + round(9 * s))); sh = np.asarray(sh.filter(ImageFilter.GaussianBlur(7 * s))) / 255 * .3
        a = np.asarray(cv).astype(np.float32); a[..., :3] *= (1 - sh)[..., None]; cv = Image.fromarray(a.round().astype(np.uint8), "RGBA")
        lay = Image.new("RGBA", (W, H)); lay.paste(im, pos); cv.alpha_composite(lay)
    return cv

# ---------- dựng bìa ----------
_fonts = {}
def font_for_cap(path, cap):
    k = (str(path), path.stat().st_mtime, round(cap, 1))
    if k not in _fonts:
        f = ImageFont.truetype(str(path), 1000); bb = f.getbbox("H", anchor="ls")
        _fonts[k] = ImageFont.truetype(str(path), cap / (-bb[1]) * 1000)
    return _fonts[k]

_bear = {}
def bearing(f, ch, right=False):
    """Khoảng trống bên trái (hoặc phải) nét mực của một chữ cái, để căn thẳng lề theo nét mực."""
    k = (id(f), ch, right)
    if k not in _bear:
        im = Image.new("L", (int(f.size * 2), int(f.size * 2))); ImageDraw.Draw(im).text((f.size * .5, f.size * 1.4), ch, font=f, fill=255, anchor="ls")
        bb = im.getbbox() or (f.size * .5, 0, f.size * .5 + f.getlength(ch), 0)
        _bear[k] = f.size * .5 + f.getlength(ch) - bb[2] if right else bb[0] - f.size * .5
    return _bear[k]

def draw_tracked(d, x, base, s, f, track, fill):
    for i, ch in enumerate(s):
        d.text((x, base), ch, font=f, fill=fill, anchor="ls")
        x += f.getlength(s[i:i+2]) - f.getlength(s[i+1:i+2]) + track * f.size if i + 1 < len(s) else f.getlength(ch)
    return x

def gradient(t, w, h):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    k = (np.clip((xx / w * .38 + yy / h * .85) / 1.12, 0, 1) ** .9)[..., None]
    a = np.array(rgb(t["from"]), np.float32); z = np.array(rgb(t["to"]), np.float32)
    n = np.random.default_rng(7).uniform(-.5, .5, (h, w, 1))  # chống sọc màu khi in
    return Image.fromarray((a * (1 - k) + z * k + n).round().clip(0, 255).astype(np.uint8), "RGB")

def render(doc, art, b=None, W=None):
    """Trả về (ảnh RGB, hộp chữ theo px). doc = {theme, texts, layout}."""
    b = b or brand(); W = W or b["canvas"]["w"]; H = round(W * b["canvas"]["h"] / b["canvas"]["w"]); s = W / U
    im = gradient(theme(b, doc["theme"]), W, H).convert("RGBA")
    lay = clamp_layout(b, doc["layout"]); al = lay["art"]; boxes = {}
    if art is not None:
        aw = round(al["w"] * s); ah = round(aw * art.height / art.width)
        a = art.resize((aw, ah), Image.LANCZOS); pos = (round(al["x"] * s), round(al["y"] * s))
        sh = Image.new("L", (W, H)); sh.paste(a.getchannel("A"), (pos[0] - round(10 * s), pos[1] + round(26 * s)))
        sh = sh.filter(ImageFilter.GaussianBlur(20 * s)).point(lambda v: int(v * .34))
        im.paste((0, 0, 0, 255), (0, 0), sh)
        full = Image.new("RGBA", (W, H)); full.paste(a, pos); im.alpha_composite(full)
        boxes["_art"] = [pos[0], pos[1], pos[0] + aw, pos[1] + ah]
        boxes["_alpha"] = full.getchannel("A")
    L = b["layout"]; d = ImageDraw.Draw(im); col = b["text_color"]
    lg = Image.open(BRAND / b["logo"]).convert("RGBA"); lh = round(L["logo"]["h"] * s)
    lg = lg.resize((round(lg.width * lh / lg.height), lh), Image.LANCZOS); p = (round(L["logo"]["x"] * s), round(L["logo"]["y"] * s))
    im.alpha_composite(lg, p); boxes["logo"] = [*p, p[0] + lg.width, p[1] + lh]
    t = lay["text"]
    rows = [k for k in LINES if doc["texts"].get(k, "").strip()]
    for k in rows:
        o = L[k]; txt = doc["texts"][k].strip(); cap = o["cap"] * t["scale"] * s
        fp = BRAND / b["fonts"][o["font"]]; f = font_for_cap(fp, cap)
        x = t["x"] * s; room = W - L["limits"]["margin_right"] * s - x
        width = f.getlength(txt) + o["track"] * f.size * len(txt)
        if width > room: cap *= room / width; f = font_for_cap(fp, cap)  # chữ dài tự thu nhỏ, không tràn
        base = (t["y"] + o["dy"] * t["scale"]) * s + cap
        end = draw_tracked(d, x - bearing(f, txt[0]), base, txt, f, o["track"], col)
        tb = f.getbbox(txt, anchor="ls"); boxes[k] = [x, base + tb[1], end - bearing(f, txt[-1], right=True), base + tb[3]]
    return im.convert("RGB"), boxes

# ---------- kiểm tra trước khi phát hành ----------
_ocr = None; _lock = threading.Lock()
def ocr(im):
    global _ocr
    with _lock:
        if _ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            _ocr = RapidOCR(intra_op_num_threads=int(os.getenv('OCR_THREADS', '2')), inter_op_num_threads=1)
        res, _ = _ocr(np.asarray(im)[..., ::-1])
    return [([min(p[0] for p in q), min(p[1] for p in q), max(p[0] for p in q), max(p[1] for p in q)], t, float(c)) for q, t, c in (res or [])]

norm = lambda s: re.sub(r"[\s·.]+", "", s).replace("–", "-").replace("—", "-")

def lum(a):
    a = a / 255.; a = np.where(a <= .03928, a / 12.92, ((a + .055) / 1.055) ** 2.4)
    return a @ np.array([.2126, .7152, .0722])

def qc(im, boxes, doc, expected_issue=None, b=None):
    """Điều kiện phát hành chính: MỌI CHỮ TRÊN ẢNH CUỐI đúng, đủ, đọc được, và không có chữ lạ.
    Kiểm tra trên điểm ảnh bằng OCR độc lập, không tin vào dữ liệu đã dùng để dựng bìa."""
    b = b or brand(); out = []; add = lambda id, name, ok, detail, gate=True: out.append(dict(id=id, name=name, ok=bool(ok), detail=detail, gate=gate))
    want = {k: doc["texts"][k].strip() for k in LINES if doc["texts"].get(k, "").strip()}
    got = {k: [] for k in want}; stray = []
    for bx, txt, c in ocr(im):
        cx, cy = (bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2
        home = next((k for k in [*want, "logo"] if k in boxes and boxes[k][0] - 40 <= cx <= boxes[k][2] + 40 and boxes[k][1] - 14 <= cy <= boxes[k][3] + 14), None)
        if home in want: got[home].append((bx[0], txt))
        elif home is None and c > .6 and len(re.sub(r"\W", "", txt)) >= 2: stray.append(txt)
    if boxes.get("_art"):  # chữ vẽ theo phối cảnh isometric nằm nghiêng 30 độ: xoay hình rồi đọc lại
        ax = [max(0, boxes["_art"][0]), max(0, boxes["_art"][1]), min(im.width, boxes["_art"][2]), min(im.height, boxes["_art"][3])]
        low = max([boxes[k][3] for k in want] or [0]); ax[1] = int(max(ax[1], low + 10))
        if ax[3] - ax[1] > 80 and ax[2] - ax[0] > 80:
            for ang in (-30, 30): stray += [t for _, t, c in ocr(im.crop(ax).rotate(ang, expand=True, fillcolor=(128, 128, 128))) if c > .8 and len(re.sub(r"[^A-Za-z]", "", t)) >= 3]
        stray = list(dict.fromkeys(stray))
    bad = []
    for k, w in want.items():
        g = "".join(t for _, t in sorted(got[k])); x0, y0, x1, y1 = [int(v) for v in boxes[k]]
        if norm(g) != norm(w):  # đọc lại riêng dòng này ở cỡ khác, vì OCR đôi khi lặp hoặc rụng chữ
            c = im.crop((max(0, x0 - 40), max(0, y0 - 25), min(im.width, x1 + 60), y1 + 25)); c = c.resize((round(c.width * .6), round(c.height * .6)), Image.LANCZOS)
            pad = Image.new("RGB", (c.width + 80, c.height + 80), c.getpixel((2, 2))); pad.paste(c, (40, 40))
            g2 = "".join(t for _, t, _ in sorted(ocr(pad), key=lambda r: r[0][0]))
            if norm(g2) != norm(w): bad.append(f"cần “{w}”, máy đọc được “{g or g2 or '(không thấy)'}”"); continue
        # OCR không phân biệt được dấu cách, nên đo thêm bề ngang nét mực so với bề ngang đúng
        z = np.asarray(im.crop((x0, y0, min(im.width, x1 + 60), y1))).astype(int); ink = np.where((np.abs(z - np.array(rgb(b["text_color"]))).max(2) < 40).any(0))[0]
        if ink.size and abs(ink[-1] - (x1 - x0)) > max(8, .02 * (x1 - x0)): bad.append(f"“{w}” có bề ngang lệch {ink[-1] - (x1 - x0):+d} px, có thể sai khoảng cách")
    add("text", "Chữ đúng và đủ", not bad and "title" in want, "; ".join(bad) or "Máy đọc lại đúng từng dòng")
    add("stray", "Không có chữ lạ trong hình", not stray, ("Thấy: " + ", ".join(stray)) if stray else "Không thấy chữ nào ngoài khối tiêu đề")
    if expected_issue: add("issue", "Đúng kỳ của sách", want.get("issue", "") == expected_issue, f"Sách kỳ {expected_issue}, bìa ghi {want.get('issue','(trống)')}")
    arr = np.asarray(im).astype(np.float64); fg = lum(np.array(rgb(b["text_color"]), np.float64)); worst = 99; al = boxes.get("_alpha"); over = []
    for k in want:
        x0, y0, x1, y1 = [int(max(0, v)) for v in boxes[k]]; L = lum(arr[y0:y1, x0:x1]).ravel()
        if not L.size: worst = 0; continue
        dist = np.abs(L - fg); bgp = L[dist > .12]
        v = 1. if bgp.size < L.size * .2 else np.percentile(bgp, 90 if fg > .5 else 10)
        worst = min(worst, (max(v, fg) + .05) / (min(v, fg) + .05))
        g = round(im.width * .02)  # khoảng cách tối thiểu giữa hình và chữ
        if al is not None and np.asarray(al)[max(0, y0 - g):y1 + g, max(0, x0 - g):x1 + g].__gt__(60).mean() > .002: over.append(want[k])
    # WCAG AA cho chữ lớn là 3:1, nhưng chính bìa ZIM có nền sáng hơn mức đó: thấp nhất đo được là 2.54:1 (Speaking 2-2026). Lấy 2.4.
    add("contrast", "Chữ đủ tương phản", worst >= 2.4, f"Thấp nhất {worst:.1f}:1")
    add("overlap", "Hình không đè hoặc sát chữ", not over, "Hình quá gần: " + ", ".join(over) if over else "Tách rời")
    add("size", "Kích thước xuất bản", min(im.size) >= 1240 and abs(im.height / im.width - 1131 / 800) < .005, f"{im.width}×{im.height} px")
    if al is not None:
        f = np.asarray(al).__gt__(60).mean(); add("art", "Hình có kích thước hợp lý", .06 < f < .6, f"Chiếm {f:.0%} mặt bìa")
    return {"pass": all(c["ok"] for c in out if c["gate"]), "checks": out}
