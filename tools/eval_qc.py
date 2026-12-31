"""Đo bộ kiểm tra phát hành trên bìa đã biết đáp án. Không gọi AI. Chạy: python tools/eval_qc.py"""
import sys, pathlib, random, json, os, functools
os.environ.update(OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', OCR_THREADS='1')
SEED = os.getenv('SEED', 'dev')  # chỉnh thuật toán trên 'dev', báo cáo số liệu trên 'test'
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from concurrent.futures import ProcessPoolExecutor
from app.core import *
from app.providers import DemoProvider, DATA
KINDS = {"good": "Bìa đúng", "good_moved": "Bìa đúng, đã đổi bố cục", "typo": "Sai một ký tự trong chữ", "case": "Sai hoa/thường", "space": "Mất dấu cách giữa hai từ", "missing": "Thiếu một dòng", "month": "Sai kỳ", "stray": "Có chữ lạ trong hình", "stray_iso": "Chữ lạ nằm nghiêng theo phối cảnh", "cover": "Hình che chữ", "faint": "Chữ mờ, thiếu tương phản"}
@functools.lru_cache(None)
def demo_art(key): return cutout(DemoProvider().generate('', key), key)
def case(a):
    kind, i = a; r = random.Random(f"{SEED}{kind}{i}"); b = brand(); t = r.choice(b["themes"]); s = r.choice([("Speaking", "Analysis"), ("Writing Task 1", "Analysis"), ("Writing Task 2", "Analysis")]); iss = f"{r.randint(1, 12)}-{r.choice([2025, 2026, 2027])}"
    spec = {"title": "IELTS", "sub1": s[0], "sub2": s[1], "issue": iss}; shown = dict(spec)
    art = demo_art(key_for(t)); lay = {"text": {"x": 81, "y": 188, "scale": 1}, "art": default_art_layout(art)}
    if kind == "good_moved": lay["text"] = {"x": r.uniform(60, 240), "y": r.uniform(160, 215), "scale": r.uniform(.8, 1.05)}
    if kind == "typo":
        k = r.choice(["title", "sub1", "sub2"]); w = shown[k]; p = r.choice([n for n, c in enumerate(w) if c.isalpha()]); op = r.choice(["drop", "swap", "sub"])
        nw = w[:p] + w[p+1:] if op == "drop" else (w[:p] + w[p+1] + w[p] + w[p+2:] if op == "swap" and p + 1 < len(w) and w[p+1] != w[p] and w[p+1] != " " else w[:p] + r.choice([c for c in "aeioust" if c != w[p].lower()]) + w[p+1:]); shown[k] = nw
    if kind == "case": shown["sub2"] = "analysis" if i % 2 else "AnaLysis"
    if kind == "space": shown["sub1"] = shown["sub1"].replace(" ", "", 1) if " " in shown["sub1"] else shown["sub1"]; 
    if kind == "space" and shown == spec: spec["sub1"], shown["sub1"] = "Writing Task 2", "WritingTask 2"
    if kind == "missing": shown[r.choice(["sub1", "sub2", "issue"])] = ""
    if kind == "month": m, y = iss.split("-"); shown["issue"] = f"{int(m) % 12 + 1}-{y}"
    if kind == "cover": lay["art"]["y"] = r.uniform(120, 260) - lay["art"]["w"] * .2; lay["art"]["x"] = r.uniform(-40, 160)
    if kind == "faint": b["text_color"] = "#%02x%02x%02x" % tuple(int(v * .75 + 255 * .25) for v in rgb(t["from"]))
    doc = {"theme": t["id"], "texts": shown, "layout": lay}; im, bx = render(doc, art, b)
    if kind.startswith("stray"):
        f = font_for_cap(BRAND / b["fonts"]["regular"], r.choice([16, 26, 40])); w = Image.new("RGBA", (500, 90)); ImageDraw.Draw(w).text((10, 60), r.choice(["Reding", "SCHOL", "Market", "Tset 01", "Lorem"]), font=f, fill=r.choice(["#222222", "white", "#8a1010"]), anchor="ls")
        if kind == "stray_iso": w = w.rotate(r.choice([-30, 30]), expand=True, resample=Image.BICUBIC)
        im.paste(w, (r.randint(350, 600), r.randint(1050, 1300)), w)
    # Hộp chữ và đáp án lấy theo dữ liệu gốc (spec), còn ảnh thì mang lỗi: giống lỗi dựng hình thật.
    ref = render({**doc, "texts": spec}, None, b)[1]; ref["_alpha"] = bx["_alpha"]
    q = qc(im, ref, {**doc, "texts": spec}, iss, b); right = q["pass"] == kind.startswith("good")
    if not right: (ROOT / "reports/qc_wrong").mkdir(parents=True, exist_ok=True); im.resize((620, 877)).save(ROOT / "reports/qc_wrong" / f"{kind}_{i}.png")
    why = "; ".join(f"{c['name']}: {c['detail']}" for c in q["checks"] if not c["ok"]) or "mọi kiểm tra đều báo đạt"
    return kind, i, right, why, shown
if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    todo = [(k, i) for k in KINDS for i in range(n * 3 if k.startswith("good") else n)]
    with ProcessPoolExecutor(min(6, os.cpu_count() or 2)) as ex: rs = list(ex.map(case, todo, chunksize=4))
    by = [{"id": k, "name": v, "n": sum(r[0] == k for r in rs), "right": sum(r[0] == k and r[2] for r in rs)} for k, v in KINDS.items()]
    good = sum(r[0].startswith("good") for r in rs)
    wrong = [f"{KINDS[k]} #{i} ({'chặn nhầm' if k.startswith('good') else 'bỏ lọt'}; chữ trên bìa: {' / '.join(s.values())}): {w}" for k, i, ok, w, s in rs if not ok]
    out = {"total": len(rs), "good": good, "bad": len(rs) - good, "by": by, "wrong": wrong}; (ROOT / "reports").mkdir(exist_ok=True); (ROOT / "reports/qc_eval.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))
    for b in by: print(f"{b['right']}/{b['n']}  {b['name']}")
    print(*wrong, sep="\n")
