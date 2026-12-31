import os, json, uuid, time, threading, pathlib, base64, secrets, re, difflib, io, traceback
from concurrent.futures import ThreadPoolExecutor
_env = pathlib.Path(__file__).resolve().parent.parent / ".env"
if _env.exists():
    for l in _env.read_text().splitlines():
        if "=" in l and not l.strip().startswith("#"): k, v = l.split("=", 1); os.environ.setdefault(k.strip(), v.strip().strip('"\''))
import numpy as np
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request
from fastapi.responses import FileResponse, Response
from PIL import Image
from . import core, book as bk, providers as pv

DATA = pv.DATA
for d in ("books", "jobs", "covers", "rejected"): (DATA / d).mkdir(exist_ok=True)
app = FastAPI(title="ZIM Cover Studio"); ai = pv.get()
pool = ThreadPoolExecutor(int(os.getenv("WORKERS", "2")))  # số lượt gọi AI song song; phần còn lại xếp hàng
_locks = {}; _g = threading.Lock()
def lock(id):
    with _g: return _locks.setdefault(id, threading.RLock())
def prompt(n): return (core.ROOT / "prompts" / f"{n}.md").read_text("utf8")
def fill(s, **k):
    for a, b in k.items(): s = s.replace("{" + a + "}", str(b))
    return s
def chk(id):
    if not re.fullmatch(r"[0-9a-f]{10}", id): raise HTTPException(404, "Không tìm thấy")
    return id
def new(): return uuid.uuid4().hex[:10]
def load(p):
    if not p.exists(): raise HTTPException(404, "Không tìm thấy")
    return json.loads(p.read_text("utf8"))
def save(p, o):  # ghi file tạm rồi đổi tên: mất điện giữa chừng không làm hỏng dữ liệu
    t = p.with_name(p.name + "." + uuid.uuid4().hex[:6]); t.write_text(json.dumps(o, ensure_ascii=False, indent=1), "utf8"); t.replace(p)
jp = lambda i: DATA / "jobs" / f"{chk(i)}.json"
docof = lambda v: {k: v[k] for k in ("theme", "texts", "layout", "art", "parts") if k in v}
cp = lambda i: DATA / "covers" / chk(i) / "cover.json"

@app.middleware("http")
async def guard(req: Request, nxt):
    pw = os.getenv("APP_PASSWORD")
    if pw and req.url.path != "/healthz":
        try: ok = secrets.compare_digest(base64.b64decode(req.headers.get("authorization", "")[6:]).decode().split(":", 1)[1].encode(), pw.encode())
        except Exception: ok = False
        if not ok: return Response("Cần mật khẩu", 401, {"WWW-Authenticate": 'Basic realm="ZIM Cover Studio"'})
    if req.method != "GET" and req.headers.get("x-zim") != "1": return Response("Yêu cầu không hợp lệ", 403)
    return await nxt(req)

@app.exception_handler(ValueError)
async def bad(_, e): return Response(json.dumps({"detail": str(e)}, ensure_ascii=False), 400, media_type="application/json")

# ---------- sách ----------
def series_of(texts):
    low = " ".join(texts.values()).lower()
    if "ielts" not in low: return ""  # PTE cũng có Writing Task 1, 2
    return "speaking" if "speaking" in low else "writing-task-1" if "task 1" in low else "writing-task-2" if "task 2" in low else ""

def read_title(pages):
    """AI đọc các trang đầu để điền chữ trên bìa. Lỗi hoặc thiếu key thì quay về đếm từ khoá; người dùng luôn xác nhận lại."""
    used = [p for p in pages if p["used"]]; head = "\n\n".join(f"[trang {p['n']}]\n{p['text'][:2500]}" for p in used[:6])[:9000]
    try:
        for _ in range(1 if ai.name == "demo" else 2):  # thỉnh thoảng AI trả về trống, hỏi lại một lần
            r = ai.json(prompt("title"), "NỘI DUNG:\n" + head, kind="title"); tx = {k: re.sub(r"\s+", " ", str(r.get(k) or "")).strip()[:30] for k in core.LINES}
            if tx["title"]: break
        if not tx["title"]: raise ValueError("AI không xác định được tên sách")
        m = re.fullmatch(r"0?(\d{1,2})\s*[-/]\s*(20\d\d)", tx["issue"]); tx["issue"] = f"{int(m[1])}-{m[2]}" if m and 1 <= int(m[1]) <= 12 else ""
        if tx["issue"] and not bk.has_issue(head, tx["issue"]): tx["issue"] = ""  # kỳ phải có thật trong sách, không nhận kỳ AI tự nghĩ ra
        return tx, series_of(tx), "AI đọc các trang đầu: " + str(r.get("why", ""))[:200]
    except Exception as e:
        traceback.print_exc(); tx, s = bk.parse_title(bk.guess(pages)); return tx, s, "AI không đọc được nên hệ thống đoán theo từ khoá."

@app.post("/api/books")
def add_book(file: UploadFile = File(...)):
    data = file.file.read(60_000_001)
    if len(data) > 60_000_000: raise ValueError("File quá lớn (tối đa 60 MB)")
    id = new(); d = DATA / "books" / id; d.mkdir(); b = bk.read_pdf(data, d); texts, series, why = read_title(b["pages"])
    b.update(id=id, name=" ".join(v for v in texts.values() if v), why=why, texts=texts, series=series, issue=texts["issue"], source=file.filename); save(d / "book.json", b); return b

def refs_for(book):
    """Bìa tham chiếu, LOẠI bìa của chính cuốn đang làm."""
    r = json.loads((core.ROOT / "references/index.json").read_text())
    own = [x for x in r if x["series"] == book["series"] and x["issue"] == book["issue"]]
    return [x for x in r if x not in own], own

def pick_themes(b, book, n):
    """Quy luật ZIM: ba cuốn cùng tháng khác hẳn tông màu; cùng một bộ thì không lặp tông của hai kỳ liền trước."""
    refs, _ = refs_for(book); k = lambda i: (lambda m, y: int(y) * 12 + int(m))(*i.split("-"))
    avoid = []
    if re.fullmatch(r"\d+-\d{4}", book["issue"]):
        now = k(book["issue"]); avoid = [r["hue"] for r in refs if k(r["issue"]) == now or (r["series"] == book["series"] and 0 < now - k(r["issue"]) <= 2)]
    def gap(t): return min([core.hue_gap(core.hue(t["from"]), h) for h in avoid] or [180])
    out = []
    for _ in range(n):
        rest = [t for t in b["themes"] if t not in out] or b["themes"]
        out.append(max(rest, key=lambda t: min([gap(t)] + [core.hue_gap(core.hue(t["from"]), core.hue(o["from"])) for o in out])))
    return [t["id"] for t in out]

# ---------- tạo bìa ----------
@app.post("/api/jobs")
def create_job(body: dict):
    b = load(DATA / "books" / chk(body["book_id"]) / "book.json"); br = core.brand()
    texts = {k: str(body.get("texts", {}).get(k, ""))[:60].strip() for k in core.LINES}
    if not texts["title"]: raise ValueError("Cần có dòng tiêu đề chính")
    # Bộ và kỳ người dùng xác nhận quyết định bìa cũ nào phải loại khỏi thư viện tham chiếu
    if not re.fullmatch(r"(1[0-2]|[1-9])-20\d\d", texts["issue"]) and (texts["issue"] or b["series"]): raise ValueError("Kỳ cần ghi dạng tháng-năm, ví dụ 11-2026")
    b["series"] = series_of(texts)
    b["issue"] = texts["issue"]; b["name"] = " ".join(v for v in texts.values() if v); off = set(body.get("skip", []))
    for p in b["pages"]: p["used"] = p["n"] not in off if "skip" in body else p["used"]
    if not any(p["used"] for p in b["pages"]): raise ValueError("Hãy giữ lại ít nhất một trang nội dung")
    save(DATA / "books" / b["id"] / "book.json", b)
    n = max(1, min(3, int(body.get("n", 2)))); ids = {t["id"] for t in br["themes"]}
    th = [body["theme"]] * n if body.get("theme") in ids else pick_themes(br, b, n)
    refs, own = refs_for(b)
    j = {"id": new(), "book_id": b["id"], "name": b["name"], "texts": texts, "n": n, "mode": "parts" if body.get("mode") == "parts" else "whole", "themes": th, "status": "queued", "step": "Đang xếp hàng", "created": time.time(), "covers": [], "log": [], "excluded": [x["file"] for x in own]}
    save(jp(j["id"]), j); pool.submit(run_job, j["id"]); return j

def grounded(quote, text):
    n = lambda s: re.sub(r"\s+", " ", s).strip().lower(); q, t = n(quote), n(text)
    if len(q) < 15: return False
    if q in t: return True
    m = difflib.SequenceMatcher(None, q, t, autojunk=False).find_longest_match(); return m.size >= .7 * len(q)

def run_job(id):
    with lock(id):
        j = load(jp(id))
        def step(s, **k): j.update(step=s, status="running", **k); j["log"].append([time.strftime("%H:%M:%S"), s]); save(jp(id), j)
        try:
            b = load(DATA / "books" / j["book_id"] / "book.json"); br = core.brand(); text = bk.used_text(b)
            if not j.get("concepts"):
                step("Đọc sách và tìm ý tưởng", stage=1)
                r = ai.json(prompt("concept"), f"TÊN SÁCH: {b['name']}\n\nNỘI DUNG:\n{text}", job=id, kind="concept")
                cs = [c for c in r["concepts"] if c.get("scene") and c.get("idea")]
                for c in cs: c["grounded"] = grounded(c.get("evidence", ""), text)
                if not cs: raise ValueError("AI không đưa ra được ý tưởng nào. Bấm Thử lại.")
                j.update(summary=r.get("summary", ""), concepts=sorted(cs, key=lambda c: not c["grounded"]))
            for i in range(len(j["covers"]), j["n"]):
                c = j["concepts"][i % len(j["concepts"])]; t = core.theme(br, j["themes"][i])
                step(f"Vẽ phương án {i+1}/{j['n']}: {c['name']}", stage=2); parts_mode = j.get("mode") == "parts"; art = None
                if parts_mode: pieces, sugg = make_parts(br, c, t, id, step)
                else: art = make_art(br, b, c, t, id, step)
                step(f"Ghép chữ, logo và kiểm tra phương án {i+1}", stage=3)
                cid = new(); d = DATA / "covers" / cid; d.mkdir()
                if art: art.save(d / "art1.png")
                cov = {"id": cid, "job": id, "name": b["name"], "issue": b["issue"], "concept": c, "versions": []}
                doc = {"theme": t["id"], "texts": j["texts"], "layout": {"text": {**br["layout"]["text_origin"], "scale": 1}, "art": core.default_art_layout(art) if art else {"x": 0, "y": 0, "w": 800}}, "art": "art1.png" if art else None}
                if parts_mode:
                    cov["library"] = []
                    for n, (im, nm) in enumerate(pieces, 1): im.save(d / f"part{n}.png"); cov["library"].append({"file": f"part{n}.png", "name": nm, "ratio": im.height / im.width})
                    cov["suggestions"] = sugg; doc["parts"] = sugg[0]["parts"]
                add_version(cov, doc, "Bản đầu tiên", br, inspect=True)
                j["covers"].append(cid)
            step("Xong", stage=4); j["status"] = "done"
        except Exception as e:
            traceback.print_exc(); j.update(status="error", error=str(e)[:400])
        save(jp(id), j)

def make_art(br, b, c, t, job, step):
    key = core.key_for(t); kn = "pure green #00FF00" if key[0] == 0 else "pure magenta #FF00FF"; refs = []
    if os.getenv("STYLE_REFS", "1") == "1":
        rs, _ = refs_for(b); r = min(rs, key=lambda r: core.hue_gap(r["hue"], core.hue(t["from"])))
        im = Image.open(core.ROOT / "references" / r["file"]).convert("RGB"); w, h = im.size; refs = [im.crop((0, h - w, w, h)).resize((512, 512))]
    note = "The attached image shows an existing cover from the same series. Use it ONLY for rendering style, camera angle and level of detail. Do not copy its objects, layout or background." if refs else ""
    p = fill(prompt("image"), style=br["style_prompt"], scene=c["scene"], color_name=t["id"], c_from=t["from"], c_to=t["to"], key=kn, ref_note=note)
    err = None
    for n in range(2):  # tối đa vẽ lại một lần
        raw = ai.generate(p, key, refs, job); (DATA / "raw").mkdir(exist_ok=True); raw.convert("RGB").save(DATA / "raw" / f"{job}_{int(time.time())}.png")
        try:
            art = core.cutout(raw, key); words = [x for _, x, s in core.ocr(core.on_key(art, (128, 128, 128))) if s > .7 and len(re.sub(r"\W", "", x)) >= 3]
            if not words: return art
            err = "Hình có chữ lạ: " + ", ".join(words[:3])
        except ValueError as e: err = str(e); art = None
        raw.convert("RGB").save(DATA / "rejected" / f"{job}_{int(time.time())}.png"); step(f"Loại bản nháp: {err}")
    if art is not None: return art  # vẫn trả về để người dùng thấy; QC sẽ chặn phát hành
    raise ValueError(err)

def make_parts(br, c, t, job, step):
    """Một lần gọi vẽ cả tờ mảng (đồng bộ phong cách, rẻ bằng một hình), rồi code tách rời và AI gợi ý cách xếp."""
    key = core.key_for(t); kn = "pure green #00FF00" if key[0] == 0 else "pure magenta #FF00FF"
    comps = ai.json(prompt("components"), f"Ý TƯỞNG: {c['idea']}\nCẢNH: {c['scene']}", job=job, kind="components")["components"][:6]
    if len(comps) < 3: raise ValueError("AI tách được quá ít mảng. Bấm Thử lại.")
    p = fill(prompt("sheet"), style=br["style_prompt"].split("Exactly ONE")[0], count=len(comps), list="\n".join(f"{i}: {x['desc']}" for i, x in enumerate(comps, 1)), c_from=t["from"], c_to=t["to"], key=kn); err = None
    for _ in range(2):
        raw = ai.generate(p, key, (), job); (DATA / "raw").mkdir(exist_ok=True); raw.convert("RGB").save(DATA / "raw" / f"{job}_{int(time.time())}.png")
        try:
            ims = core.split_sheet(core.cutout(raw, key))
            if len(ims) >= 3: break
            err = f"chỉ tách được {len(ims)} mảng"
        except ValueError as e: err = str(e)
        raw.convert("RGB").save(DATA / "rejected" / f"{job}_{int(time.time())}.png"); step(f"Loại bản nháp: {err}")
    else: raise ValueError(err)
    step("Tìm cách xếp các mảng"); lib = [{"file": f"part{n}.png"} for n in range(1, len(ims) + 1)]
    sugg, names = suggest(c, lib, {l["file"]: im for l, im in zip(lib, ims)}, job)
    return [(im, names.get(str(n)) or f"Mảng {n}") for n, im in enumerate(ims, 1)], sugg

SHAPES = ["khối đi theo đường chéo từ trái-trên xuống phải-dưới", "khối gọn: vật mang ở giữa, các mảng khác tựa sát quanh chân nó", "vật mang ở bên phải, các mảng khác nối tiếp nhau ra trước, xuống trái"]
def suggest(c, lib, imgs, job):
    from PIL import ImageDraw
    f = core.font_for_cap(core.BRAND / core.brand()["fonts"]["bold"], 32); rows = (len(lib) + 2) // 3; sh = Image.new("RGB", (1300, 440 * rows + 20), (150, 150, 150)); d = ImageDraw.Draw(sh)
    for i, l in enumerate(lib): q = imgs[l["file"]].copy(); q.thumbnail((370, 360)); x, y = 30 + i % 3 * 430, 60 + i // 3 * 440; sh.paste(q, (x, y), q); d.text((x, y - 48), str(i + 1), font=f, fill="red")
    info = "; ".join(f"số {i+1}: cao/rộng = {imgs[l['file']].height / imgs[l['file']].width:.2f}" for i, l in enumerate(lib)); names = {}; out = []
    def one(s):
        try: return ai.json(prompt("arrange"), f"Ý TƯỞNG: {c['idea']}\nCẢNH: {c['scene']}\nBỐ CỤC CẦN LÀM: {s}\nMẢNG: {info}", job=job, image=sh, kind="arrange")
        except pv.BudgetError: raise
        except Exception as e: traceback.print_exc(); return None
    with ThreadPoolExecutor(3) as ex: res = list(ex.map(one, SHAPES))
    for r in res:
        try:
            ps = [{"id": new(), "file": lib[int(p["n"]) - 1]["file"], "x": float(p["x"]), "y": float(p["y"]), "w": max(60., min(620., float(p["w"])))} for p in r["parts"][:9] if 1 <= int(p["n"]) <= len(lib)]
            if len(ps) < 2: continue
            names.update({str(k): str(v)[:40] for k, v in (r.get("names") or {}).items()}); ps = core.tidy(ps, imgs); out.append({"name": str(r.get("name", ""))[:60], "why": str(r.get("why", ""))[:200], "parts": ps, "joined": core.joined(ps, imgs), "kinds": len({p["file"] for p in ps})})
        except (KeyError, TypeError, ValueError): continue
    if not out:  # AI không gợi ý được: xếp mặc định quanh mảng lớn nhất để người dùng kéo tiếp
        ps = [{"id": new(), "file": l["file"], "x": 430 + (i and (-1) ** i * 170), "y": 800 + i * 45, "w": 340 if i == 0 else 190} for i, l in enumerate(lib)]; ps = core.tidy(ps, imgs); out = [{"name": "Xếp mặc định", "why": "", "parts": ps, "joined": core.joined(ps, imgs), "kinds": len(lib)}]
    return sorted(out, key=lambda o: (-(o["joined"] > .97), -o["kinds"])), names

def part_images(d, parts): return {f: Image.open(d / f).convert("RGBA") for f in {p["file"] for p in parts}}
def clean_parts(c, raw):
    lib = {l["file"] for l in c["library"]}; f = lambda v, a, b: round(max(a, min(b, float(v))), 1)
    ps = [{"id": str(p.get("id") or new())[:16], "file": p["file"], "x": f(p["x"], 0, 800), "y": f(p["y"], 150, 1131), "w": f(p["w"], 30, 760)} for p in raw[:16] if p.get("file") in lib]
    if not ps: raise ValueError("Cần ít nhất một mảng trên bìa")
    return ps

def add_version(cov, doc, note, br, inspect=False, allowed=None):
    d = DATA / "covers" / cov["id"]; v = len(cov["versions"]) + 1; doc = {**doc, "layout": core.clamp_layout(br, doc["layout"])}
    imgs = part_images(d, doc["parts"]) if doc.get("parts") else None
    art = core.compose(doc["parts"], imgs, br["canvas"]["w"], br["canvas"]["h"]) if imgs else Image.open(d / doc["art"]).convert("RGBA"); im, bx = core.render(doc, art, br); im.save(d / f"v{v}.png", dpi=(150, 150))
    q = core.qc(im, bx, doc, cov["issue"] or None, br); look = art
    if imgs:
        k = core.joined(doc["parts"], imgs); ok = k > .97; q["checks"].append({"id": "joined", "name": "Hình liền một khối", "ok": ok, "detail": "Các mảng nối liền nhau" if ok else f"Có mảng đứng rời, chiếm {1 - k:.0%} diện tích hình", "gate": True}); q["pass"] = q["pass"] and ok
        x0, y0, x1, y1 = art.getbbox(); m = max(x1 - x0, y1 - y0) + 40; look = Image.new("RGBA", (m, m)); look.paste(art, ((m - x1 - x0) // 2, (m - y1 - y0) // 2))
    prev = cov["versions"][-1] if cov["versions"] else None
    if inspect:
        try: r = ai.json(prompt("inspect"), "Kiểm tra hình này.", job=cov["job"], image=core.on_key(look, (225, 225, 225)).resize((768, 768)), kind="inspect"); cov["inspect"] = {"id": "ai", "name": "AI soi lỗi hình (tham khảo)", "ok": bool(r.get("ok")), "detail": "; ".join(r.get("issues", [])) or "Không thấy lỗi", "gate": False}
        except Exception as e: cov["inspect"] = {"id": "ai", "name": "AI soi lỗi hình (tham khảo)", "ok": False, "detail": f"Chưa soi được: {str(e)[:120]}", "gate": False}
    if cov.get("inspect"): q["checks"].append(cov["inspect"])
    alpha = bx.pop("_alpha", None); ver = {**doc, "v": v, "note": note, "time": time.strftime("%H:%M %d/%m"), "qc": q, "boxes": bx, "brand": br}
    if prev and allowed is not None:
        a, c = [np.asarray(x).astype(int) for x in (Image.open(d / f"v{prev['v']}.png").convert("RGB"), im)]
        out = np.ones(a.shape[:2], bool)
        if isinstance(allowed, str): out = np.asarray(alpha) == 255  # đổi màu nền: phần hình phải giữ nguyên
        else:
            for x0, y0, x1, y1 in allowed: out[max(0, int(y0)):int(y1) + 1, max(0, int(x0)):int(x1) + 1] = False
        ch = int((np.abs(a - c).max(2) > 0)[out].sum()); ver["diff"] = {"outside_changed": ch, "outside_total": int(out.sum())}
    cov["versions"].append(ver); save(d / "cover.json", cov); return cov

@app.post("/api/jobs/{id}/retry")
def retry(id: str):
    j = load(jp(id))
    if j["status"] != "error": raise ValueError("Lượt này không ở trạng thái lỗi")
    j.update(status="queued", step="Đang xếp hàng", error=None); save(jp(id), j); pool.submit(run_job, id); return j
@app.get("/api/jobs/{id}")
def get_job(id: str): return load(jp(id))
@app.get("/api/jobs")
def jobs():
    r = sorted((json.loads(p.read_text("utf8")) for p in (DATA / "jobs").glob("*.json")), key=lambda j: -j["created"])[:40]
    return [{k: j.get(k) for k in ("id", "name", "status", "step", "covers", "created", "error")} for j in r]
@app.get("/api/books/{id}")
def get_book(id: str): return load(DATA / "books" / chk(id) / "book.json")
@app.get("/api/books/{id}/p{n}.jpg")
def thumb(id: str, n: int):
    p = DATA / "books" / chk(id) / f"p{n}.jpg"
    if not p.exists(): raise HTTPException(404)
    return FileResponse(p)

# ---------- chỉnh sửa ----------
@app.get("/api/covers/{id}")
def get_cover(id: str): return load(cp(id))
@app.get("/api/covers/{id}/v{v}.png")
def png(id: str, v: int, dl: int = 0):
    c = load(cp(id)); p = cp(id).parent / f"v{v}.png"
    if not p.exists(): raise HTTPException(404)
    ok = c["versions"][v - 1]["qc"]["pass"]; nm = re.sub(r"[^\w\-]+", "_", c["name"].split(" - ")[0]) + f"_v{v}{'' if ok else '_CHUA-DAT'}.png"
    return FileResponse(p, filename=nm if dl else None)

@app.post("/api/covers/{id}/edit")
def edit(id: str, body: dict):
    """Sửa chữ / màu / bố cục: chỉ dựng lại, không gọi AI."""
    with lock(id):
        c = load(cp(id)); cur = c["versions"][-1]; doc = docof(cur); br = cur["brand"]; notes = []; allowed = []; s = br["canvas"]["w"] / 800
        if "texts" in body:
            tx = {k: str(body["texts"].get(k, doc["texts"][k]))[:60].strip() for k in core.LINES}; ch = [k for k in core.LINES if tx[k] != doc["texts"][k]]
            doc["texts"] = tx; notes += [f"chữ “{tx[k]}”" for k in ch]
            _, nb = core.render(doc, None, br)
            for k in ch:
                for bx in (cur["boxes"].get(k), nb.get(k)):
                    if bx: allowed.append([bx[0] - 8, bx[1] - 8, bx[2] + 8, bx[3] + 8])
        if body.get("theme") and body["theme"] != doc["theme"]: doc["theme"] = body["theme"]; notes.append("màu nền " + core.theme(br, body["theme"])["name"]); allowed = "theme" if len(notes) == 1 else None
        if "layout" in body and core.clamp_layout(br, body["layout"]) != doc["layout"]: doc["layout"] = body["layout"]; notes.append("bố cục"); allowed = None
        if "parts" in body and doc.get("parts"):
            ps = clean_parts(c, body["parts"])
            if ps != doc["parts"]: doc["parts"] = ps; notes.append("cách xếp mảng"); allowed = None
        if not notes: return c
        return add_version(c, doc, "Đổi " + ", ".join(notes), br, allowed=allowed)

@app.post("/api/covers/{id}/rebrand")
def rebrand(id: str):
    with lock(id):
        c = load(cp(id)); cur = c["versions"][-1]; br = core.brand(); return add_version(c, docof(cur), "Áp dụng nhận diện hiện hành", br)
@app.post("/api/covers/{id}/revert/{v}")
def revert(id: str, v: int):
    with lock(id):
        c = load(cp(id))
        if not 1 <= v <= len(c["versions"]): raise ValueError("Không có bản này")
        o = c["versions"][v - 1]; return add_version(c, docof(o), f"Quay lại bản {v}", o["brand"])

@app.get("/api/covers/{id}/bg{v}.jpg")
def bg(id: str, v: int):
    """Nền + chữ, không có hình: lớp dưới cho khung kéo thả."""
    c = load(cp(id))
    if not 1 <= v <= len(c["versions"]): raise HTTPException(404)
    o = c["versions"][v - 1]; im, _ = core.render(docof(o), None, o["brand"]); b = io.BytesIO(); im.save(b, "JPEG", quality=92); return Response(b.getvalue(), media_type="image/jpeg")
@app.get("/api/covers/{id}/part{n}.png")
def part_png(id: str, n: int):
    p = cp(id).parent / f"part{n}.png"
    if not p.exists(): raise HTTPException(404)
    return FileResponse(p)

@app.post("/api/covers/{id}/suggest")
def suggest_again(id: str):
    c = load(cp(id))
    if not c.get("library"): raise ValueError("Bìa này không dùng chế độ ghép mảng")
    s, _ = suggest(c["concept"], c["library"], part_images(cp(id).parent, c["library"]), c["job"])
    with lock(id): c = load(cp(id)); c["suggestions"] = s; save(cp(id), c)
    return c

@app.post("/api/covers/{id}/part")
def new_part(id: str, body: dict):
    c = load(cp(id)); rq = str(body.get("request", "")).strip()[:300]
    if not rq: raise ValueError("Hãy mô tả mảng cần vẽ")
    if not c.get("library"): raise ValueError("Bìa này không dùng chế độ ghép mảng")
    if c.get("busy"): raise ValueError("Bìa này đang được sửa, đợi một chút")
    if len(c["library"]) >= 20: raise ValueError("Kho mảng đã đầy (20 mảng)")
    c.update(busy=time.time(), error=None); save(cp(id), c); pool.submit(run_part, id, rq, body.get("replace")); return c

def run_part(id, rq, rep):
    """AI vẽ riêng một mảng mới. Thay thế thì giữ nguyên chân và bề ngang của mảng cũ; các mảng khác không bị vẽ lại."""
    with lock(id):
        c = load(cp(id))
        try:
            cur = c["versions"][-1]; br = cur["brand"]; d = cp(id).parent; imgs = part_images(d, cur["parts"]); t = core.theme(br, cur["theme"]); key = core.key_for(t)
            art = core.compose(cur["parts"], imgs, 800, 1131); ref = core.on_key(art, (150, 150, 150)).crop(art.getbbox()); ref.thumbnail((640, 640)); sq = Image.new("RGB", (640, 640), (150, 150, 150)); sq.paste(ref, ((640 - ref.width) // 2, (640 - ref.height) // 2))
            raw = ai.generate(fill(prompt("part"), request=rq, key="pure green #00FF00" if key[0] == 0 else "pure magenta #FF00FF"), key, [sq], c["job"])
            im = core.split_sheet(core.cutout(raw, key))[0]; n = len(c["library"]) + 1; im.save(d / f"part{n}.png"); ratio = im.height / im.width; c["library"].append({"file": f"part{n}.png", "name": rq[:40], "ratio": ratio})
            ps = [dict(p) for p in cur["parts"]]; old = next((p for p in ps if p["id"] == rep), None); al = None; s = br["canvas"]["w"] / 800; H = br["canvas"]["h"]
            if old:
                r0 = imgs[old["file"]].height / imgs[old["file"]].width; foot = old["y"] + old["w"] * r0 / 2; was = dict(old); old.update(file=f"part{n}.png", y=round(foot - old["w"] * ratio / 2, 1))
                h = old["w"] * max(r0, ratio); al = [[(was["x"] - was["w"] / 2) * s - 75 * s, (foot - h) * s - 40 * s, (was["x"] + was["w"] / 2) * s + 75 * s, foot * s + 100 * s]]
            else: ps.append({"id": new(), "file": f"part{n}.png", "x": 430, "y": 820, "w": 200})
            c["busy"] = None; add_version(c, {**docof(cur), "parts": ps}, ("Thay mảng: " if old else "Thêm mảng: ") + rq, br, inspect=True, allowed=al)
        except Exception as e: traceback.print_exc(); c = {**load(cp(id)), "busy": None, "error": str(e)[:400]}; save(cp(id), c)

@app.post("/api/covers/{id}/object")
def edit_object(id: str, body: dict):
    c = load(cp(id)); rq = str(body.get("request", "")).strip()[:300]; bx = [max(0., min(1., float(v))) for v in body["box"]]
    if c.get("library"): raise ValueError("Bìa ghép mảng: hãy chọn mảng rồi bấm Thay mảng")
    if not rq: raise ValueError("Hãy mô tả bạn muốn đổi mảng này thành gì")
    if c.get("busy"): raise ValueError("Bìa này đang được sửa, đợi một chút")
    c.update(busy=time.time(), error=None); save(cp(id), c); pool.submit(run_object, id, bx, rq); return c

def run_object(id, fb, rq):
    with lock(id):
        c = load(cp(id))
        try:
            cur = c["versions"][-1]; br = cur["brand"]; d = cp(id).parent; art = Image.open(d / cur["art"]).convert("RGBA"); a = cur["layout"]["art"]; k = art.width / a["w"]; H = 800 * br["canvas"]["h"] / br["canvas"]["w"]
            box = [(fb[0] * 800 - a["x"]) * k, (fb[1] * H - a["y"]) * k, (fb[2] * 800 - a["x"]) * k, (fb[3] * H - a["y"]) * k]
            box = [int(max(0, min(art.width if i % 2 == 0 else art.height, v))) for i, v in enumerate(box)]
            if box[2] - box[0] < 24 or box[3] - box[1] < 24: raise ValueError("Khung quá nhỏ hoặc nằm ngoài hình. Hãy khoanh trọn mảng cần đổi.")
            g = round(.12 * max(box[2] - box[0], box[3] - box[1])); box = [max(0, box[0] - g), max(0, box[1] - g), min(art.width, box[2] + g), min(art.height, box[3] + g)]  # khoanh hơi hụt vẫn được
            om = core.object_mask(art, box); clean = core.erase(art, om); slot = core.object_slot(om, box); t = core.theme(br, cur["theme"]); key = core.key_for(t)
            if re.match(r"\s*(xo[áa]|bỏ|gỡ)\b", rq.lower()): new_art = clean  # chỉ xoá thì không cần gọi AI
            else:
                w, h = slot[2] - slot[0], slot[3] - slot[1]; m = max(w, h) * 1.5; cx, cy = (slot[0] + slot[2]) / 2, (slot[1] + slot[3]) / 2
                ref = core.on_key(art, (200, 200, 200)).crop([round(v) for v in (cx - m, cy - m, cx + m, cy + m)]).resize((512, 512), Image.LANCZOS)
                p = fill(prompt("edit"), request=rq, ratio="wider than tall" if w > 1.25 * h else "taller than wide" if h > 1.25 * w else "about as wide as tall", key="pure green #00FF00" if key[0] == 0 else "pure magenta #FF00FF")
                raw = ai.generate(p, key, [ref], c["job"]); new_art = core.place(clean, core.cutout(raw, key), slot)
            fb = [(box[0] / k + a["x"]) / 800, (box[1] / k + a["y"]) / H, (box[2] / k + a["x"]) / 800, (box[3] / k + a["y"]) / H]
            fn = f"art{len(c['versions']) + 1}.png"; new_art.save(d / fn); s = br["canvas"]["w"] / 800; W, Hh = br["canvas"]["w"], br["canvas"]["h"]
            pad = 75 * s; al = [[fb[0] * W - pad, fb[1] * Hh - 40 * s, fb[2] * W + pad, fb[3] * Hh + 100 * s]]  # vùng khoanh cộng bóng đổ của nó
            c["busy"] = None; add_version(c, {**{x: cur[x] for x in ("theme", "texts", "layout")}, "art": fn}, f"Đổi mảng: {rq}", br, inspect=True, allowed=al)
        except Exception as e: traceback.print_exc(); c.update(busy=None, error=str(e)[:400]); save(cp(id), c)

# ---------- nhận diện ----------
@app.get("/api/brand")
def get_brand(): return core.brand()
@app.get("/brand/logo.png")
def logo(): return FileResponse(core.BRAND / core.brand()["logo"], headers={"Cache-Control": "no-store"})
@app.post("/api/brand")
def set_brand(body: dict):
    with lock("brand"):
        b = core.brand(); hx = lambda v: v.lower() if re.fullmatch(r"#[0-9a-fA-F]{6}", str(v)) else (_ for _ in ()).throw(ValueError(f"Mã màu không hợp lệ: {v}"))
        if "themes" in body:
            if not body["themes"]: raise ValueError("Cần ít nhất một màu")
            b["themes"] = [{"id": re.sub(r"[^\w\-]", "", str(t.get("id") or new())), "name": str(t["name"])[:30], "from": hx(t["from"]), "to": hx(t["to"])} for t in body["themes"]]
        if "text_color" in body: b["text_color"] = hx(body["text_color"])
        if "style_prompt" in body: b["style_prompt"] = str(body["style_prompt"])[:1500]
        save(core.BRAND / "brand.json", b); return b
@app.post("/api/brand/file")
def brand_file(kind: str = Form(...), file: UploadFile = File(...)):
    data = file.file.read(12_000_000)
    with lock("brand"):
        b = core.brand()  # tên file luôn mới: bìa cũ vẫn dựng lại được bằng logo/font cũ
        if kind == "logo":
            im = Image.open(io.BytesIO(data)).convert("RGBA"); bb = im.getchannel("A").getbbox()
            if not bb or im.getchannel("A").getextrema()[0] == 255: raise ValueError("Logo cần là PNG nền trong suốt")
            n = f"logo-{new()}.png"; im.crop(bb).save(core.BRAND / n); b["logo"] = n
        elif kind in ("bold", "regular"):
            from PIL import ImageFont
            try: ImageFont.truetype(io.BytesIO(data), 40)
            except Exception: raise ValueError("File font không đọc được (cần .ttf hoặc .otf)")
            n = f"fonts/{new()}.ttf"; (core.BRAND / n).write_bytes(data); b["fonts"][kind] = n
        else: raise ValueError("Loại file không hợp lệ")
        save(core.BRAND / "brand.json", b); return b

@app.get("/api/status")
def status():
    f = core.ROOT / "reports/qc_eval.json"
    return {"provider": ai.name, "services": ai.status(), "images": pv.Ledger.today(), "limit": pv.Ledger.limit(), "qc_eval": json.loads(f.read_text()) if f.exists() else None}
@app.get("/vendor/konva.js")
def konva(): return FileResponse(core.ROOT / "app/static/vendor/konva.min.js", media_type="text/javascript")
@app.get("/healthz")
def health(): return {"ok": True}
@app.get("/")
def index(): return FileResponse(core.ROOT / "app/static/index.html", headers={"Cache-Control": "no-store"})

@app.on_event("startup")
def resume():
    """Máy khởi động lại giữa chừng: lượt dở được xếp hàng lại, bước đã xong không trả tiền lần nữa."""
    for p in (DATA / "jobs").glob("*.json"):
        if json.loads(p.read_text("utf8"))["status"] in ("queued", "running"): pool.submit(run_job, p.stem)
    for p in (DATA / "covers").glob("*/cover.json"):
        c = json.loads(p.read_text("utf8"))
        if c.get("busy"): c.update(busy=None, error="Máy khởi động lại khi đang sửa. Hãy bấm sửa lại."); save(p, c)
