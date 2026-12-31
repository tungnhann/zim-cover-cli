"""Tải bìa ZIM làm thư viện tham chiếu: ảnh nhỏ + nhãn (series, kỳ) + màu nền đo được.
Nhãn series/kỳ dùng để hệ thống tự loại bìa của chính cuốn đang làm."""
import re, json, io, html, colorsys, pathlib, concurrent.futures as cf
import httpx
from PIL import Image
ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "references"
M = {m: i + 1 for i, m in enumerate("january february march april may june july august september october november december".split())}
c = httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, follow_redirects=True, timeout=40)

def one(path):
    h = c.get("https://zim.vn" + path).text
    title = html.unescape(re.search(r"<title>([^<]*)", h)[1])
    s = "speaking" if "Speaking" in title else "writing-task-1" if "Task 1" in title else "writing-task-2"
    m = re.search(r"tháng (\d+)/(\d{4})", title)
    og = re.search(r'property="og:image"[^>]*content="([^"]+)"', h) or re.search(r'content="([^"]+)"[^>]*property="og:image"', h)
    url = html.unescape(og[1]) if og else None
    if not (m and url): return {"path": path, "skip": title, "url": url}
    issue = f"{int(m[1])}-{m[2]}"
    im = Image.open(io.BytesIO(c.get(url).content)).convert("RGB")
    if not 1.35 < im.height / im.width < 1.48: return {"path": path, "skip": f"tỉ lệ {im.size}", "url": url}
    w, hh = im.size
    px = lambda x, y: "#%02x%02x%02x" % im.getpixel((int(x * w), int(y * hh)))
    a, b = px(.04, .05), px(.04, .955)
    hue = round(colorsys.rgb_to_hsv(*[int(a[i:i+2], 16) / 255 for i in (1, 3, 5)])[0] * 360)
    f = f"{s}_{issue}.jpg"
    im.resize((400, round(400 * hh / w))).save(OUT / f, quality=88)
    return {"file": f, "series": s, "issue": issue, "from": a, "to": b, "hue": hue, "source": "https://zim.vn" + path}

if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    slugs = (ROOT / "tools/ref_slugs.txt").read_text().split()
    with cf.ThreadPoolExecutor(8) as ex: rows = list(ex.map(one, slugs))
    ok = sorted([r for r in rows if "file" in r], key=lambda r: (r["issue"].split("-")[1], int(r["issue"].split("-")[0]), r["series"]))
    (OUT / "index.json").write_text(json.dumps(ok, indent=1, ensure_ascii=False))
    for r in ok: print(r["issue"], r["series"], r["from"], r["to"], r["hue"])
    for r in rows:
        if "skip" in r: print("SKIP", r)
