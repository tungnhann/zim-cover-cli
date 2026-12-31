"""Thử chế độ Ghép mảng trên trình duyệt (PROVIDER=demo). python tests/e2e_parts.py http://localhost:8766 sach.pdf anh.png"""
import sys, re
from playwright.sync_api import sync_playwright
U, PDF, SHOT = sys.argv[1:4]
with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome"); g = b.new_page(viewport={"width": 1280, "height": 1500}); errs = []; g.on("pageerror", lambda e: errs.append(str(e)))
    g.goto(U); g.set_input_files("#pdf", PDF); g.wait_for_selector("#run"); g.fill("#t-issue", "11-2026"); g.select_option("#n", "1"); g.select_option("#md", "parts"); g.click("#run")
    g.wait_for_selector(".var img", timeout=60000); g.click(".var a.b"); g.wait_for_selector("#kv canvas"); g.wait_for_timeout(600); cid = g.url.split("/")[-1]
    get = lambda: g.evaluate(f"fetch('/api/covers/{cid}').then(r=>r.json())")
    def wait(k):
        g.wait_for_function(f"document.querySelectorAll('#hs > div').length=={k}", timeout=40000); g.wait_for_timeout(500); v = get()["versions"][-1]; print("bản", k, v["note"], "|", len(v["parts"]), "mảng |", g.inner_text("#tag"), "|", v.get("diff")); return v
    def at(q): c = g.locator("#cv").bounding_box(); return c["x"] + c["width"] * q["x"] / 800, c["y"] + c["width"] * q["y"] / 800
    v = get()["versions"][-1]; q = v["parts"][-1]; x, y = at(q)
    g.mouse.move(x, y); g.mouse.down(); g.mouse.move(x - 40, y - 12, steps=6); g.mouse.up(); assert g.is_enabled("#sp"); g.click("#sp"); w = wait(2)
    assert w["parts"][-1]["x"] < q["x"] - 30, "kéo phải lưu"; assert [a for a in w["parts"][:-1]] == v["parts"][:-1], "mảng khác giữ nguyên"
    x, y = at(w["parts"][-1]); g.mouse.click(x, y); g.click("[data-a=dup]"); g.wait_for_timeout(300); g.click("[data-a=down]"); g.wait_for_timeout(300); g.click("#sp"); assert len(wait(3)["parts"]) == len(v["parts"]) + 1
    g.click("[data-g='0']"); g.wait_for_timeout(300); g.click("[data-a=undo]"); g.wait_for_timeout(300); g.locator("[data-f]").first.click(); g.wait_for_timeout(300); g.click("[data-a=del]"); g.wait_for_timeout(300)
    g.click("#sw button[data-t=cam]"); wait(4)
    q = get()["versions"][-1]["parts"][-1]; g.mouse.click(*at(q)); g.fill("#rq", "khối đỏ"); g.click("#pr"); wait(5)
    g.click("#sa"); g.wait_for_timeout(1500); g.evaluate("scrollTo(0,0)"); g.screenshot(path=SHOT); print("lỗi JS:", errs); assert not errs; b.close()
