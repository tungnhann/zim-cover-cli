"""Mọi lời gọi AI đi qua đây. PROVIDER=cli (Claude Code + Codex CLI, gói tháng) hoặc demo (hình vẽ mẫu, không tốn tiền)."""
import os, json, base64, subprocess, tempfile, io, time, threading, pathlib, re, math
from PIL import Image, ImageDraw
from .core import ROOT

DATA = pathlib.Path(os.getenv("DATA_DIR", ROOT / "data")); DATA.mkdir(exist_ok=True, parents=True)
_l = threading.Lock()
_codex = threading.Semaphore(int(os.getenv("CODEX_PARALLEL", "2")))

class BudgetError(RuntimeError): pass

class Ledger:
    """Gói tháng không tính tiền từng lượt, nên đếm số lượt. usd_equiv là giá API tương đương do Claude Code tự ước tính."""
    f = DATA / "ledger.jsonl"
    @classmethod
    def rows(c): return [json.loads(x) for x in c.f.read_text().splitlines()] if c.f.exists() else []
    @classmethod
    def today(c): d = time.strftime("%F"); return sum(r["t"].startswith(d) and r["kind"].startswith("image") for r in c.rows())
    @classmethod
    def limit(c): return int(os.getenv("MAX_IMAGES_PER_DAY", "40"))
    @classmethod
    def check(c):
        if c.today() >= c.limit(): raise BudgetError(f"Đã vẽ {c.limit()} hình hôm nay, chạm giới hạn tự đặt để giữ hạn mức gói ChatGPT. Tăng MAX_IMAGES_PER_DAY trong .env nếu muốn chạy tiếp.")
    @classmethod
    def add(c, **row):
        with _l: c.f.open("a").write(json.dumps({"t": time.strftime("%F %T"), **row}, ensure_ascii=False) + "\n")

def log_call(kind, prompt, result, job=None):
    with _l: (DATA / "runs.jsonl").open("a").write(json.dumps({"t": time.strftime("%F %T"), "job": job, "kind": kind, "prompt": prompt, "result": result}, ensure_ascii=False) + "\n")

def parse_json(s):
    m = re.search(r"\{.*\}", s, re.S)
    if not m: raise ValueError("AI không trả về JSON")
    return json.loads(m[0])

def run_cli(cmd, stdin, cwd, timeout, what):
    """Gọi CLI đã đăng nhập sẵn trên máy. Xoá biến API key để không vô tình tính tiền API thay vì dùng gói tháng."""
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY", "CLAUDECODE")}
    try: r = subprocess.run(cmd, input=stdin, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError: raise RuntimeError(f"Máy chưa cài {what}. Chạy ./setup.sh")
    except subprocess.TimeoutExpired: raise RuntimeError(f"{what} chạy quá {timeout} giây. Bấm Thử lại.")
    return r

def explain(what, text, login):
    t = text.lower()
    if "limit" in t and any(w in t for w in ("usage", "rate", "reached", "hit your")): return f"{what} đã hết hạn mức của gói tháng. Đợi hạn mức làm mới rồi bấm Thử lại. ({text.strip()[-160:]})"
    if any(w in t for w in ("not logged in", "/login", "unauthorized", "401", "authentication")): return f"{what} chưa đăng nhập. Mở terminal, chạy: {login}"
    return f"{what} báo lỗi: {text.strip()[-300:]}"

class CliProvider:
    """Chữ: Claude Code (claude -p). Hình: Codex CLI ($imagegen). Dùng phiên đăng nhập gói tháng của chính người ngồi máy."""
    name = "cli"; model = os.getenv("CLAUDE_MODEL", "sonnet"); engine = os.getenv("TEXT_ENGINE", "claude"); _st = (0, None)
    def status(self):
        if time.time() - self._st[0] > 60:
            def ok(cmd, good):
                try: r = subprocess.run(cmd, capture_output=True, text=True, timeout=20); return r.returncode == 0 and good in (r.stdout + r.stderr).lower().replace(" ", "")
                except Exception: return False
            CliProvider._st = (time.time(), ([] if self.engine == "codex" else [{"name": f"Claude Code ({self.model})", "ok": ok(["claude", "auth", "status"], '"loggedin":true'), "hint": "Mở terminal, chạy: claude auth login"}]) +
                                            [{"name": "Codex CLI (chữ và hình)" if self.engine == "codex" else "Codex CLI (vẽ hình)", "ok": ok(["codex", "login", "status"], "loggedin"), "hint": "Mở terminal, chạy: codex login"}])
        return self._st[1]
    def _codex_json(self, system, user, job, image, kind):
        """Codex làm cả phần chữ. Sandbox chỉ đọc, thư mục làm việc là thư mục tạm trống."""
        for i in range(2):
            t = time.time()
            with _codex, tempfile.TemporaryDirectory() as d:
                args = []
                if image is not None: image.convert("RGB").save(f"{d}/image.png"); args = ["-i", f"{d}/image.png"]
                r = run_cli(["codex", "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "-s", "read-only", "-C", d, "-o", f"{d}/last.txt", *args, "-"],
                            system + "\nKhông chạy lệnh, không đọc file, không tạo ảnh. Chỉ trả lời bằng JSON, không kèm lời dẫn.\n\n---\n" + user, d, 240, "Codex CLI")
                f = pathlib.Path(d, "last.txt"); out = f.read_text() if f.exists() else ""
            if not out.strip(): raise RuntimeError(explain("Codex CLI", r.stderr or r.stdout, "codex login"))
            Ledger.add(job=job, kind=kind, model="codex", sec=round(time.time() - t, 1)); log_call(kind, system + "\n---\n" + user, out, job)
            try: return parse_json(out)
            except ValueError:
                if i: raise
    def json(self, system, user, job=None, image=None, kind="text"):
        if self.engine == "codex": return self._codex_json(system, user, job, image, kind)
        content = [{"type": "text", "text": user}]
        if image is not None:
            b = io.BytesIO(); image.convert("RGB").save(b, "JPEG", quality=88); content.insert(0, {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(b.getvalue()).decode()}})
        msg = json.dumps({"type": "user", "message": {"role": "user", "content": content}}, ensure_ascii=False) + "\n"
        # Không cấp công cụ nào: nội dung sách không thể khiến Claude đọc file hay chạy lệnh trên máy.
        cmd = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence", "--model", self.model, "--system-prompt", system + "\nChỉ trả về JSON, không kèm lời dẫn."]
        for i in range(2):
            t = time.time()
            with tempfile.TemporaryDirectory() as d: r = run_cli(cmd, msg, d, 240, "Claude Code")
            res = next((x for x in (json.loads(l) for l in reversed(r.stdout.splitlines()) if l.startswith("{")) if x.get("type") == "result"), None)
            if not res or res.get("is_error"): raise RuntimeError(explain("Claude Code", (res or {}).get("result") or r.stderr or r.stdout, "claude auth login"))
            out = res["result"]; Ledger.add(job=job, kind=kind, model=self.model, sec=round(time.time() - t, 1), usd_equiv=res.get("total_cost_usd")); log_call(kind, system + "\n---\n" + user, out, job)
            try: return parse_json(out)
            except ValueError:
                if i: raise
    def generate(self, prompt, key_rgb, refs=(), job=None):
        Ledger.check(); t = time.time()
        with _codex, tempfile.TemporaryDirectory() as d:
            args = []
            for i, r in enumerate(refs): r.convert("RGB").save(f"{d}/ref{i}.png"); args += ["-i", f"{d}/ref{i}.png"]
            # Sandbox chỉ cho ghi trong thư mục tạm này.
            cmd = ["codex", "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "-s", "workspace-write", "-C", d, "-o", f"{d}/last.txt", *args, "-"]
            r = run_cli(cmd, "$imagegen Generate exactly one square 1024x1024 image from the brief below, then copy the generated PNG to ./out.png in the current directory. Do not edit or post-process the image and do nothing else.\n\nBRIEF:\n" + prompt, d, 420, "Codex CLI")
            f = pathlib.Path(d, "out.png")
            if not f.exists(): raise RuntimeError(explain("Codex CLI", (pathlib.Path(d, "last.txt").read_text() if pathlib.Path(d, "last.txt").exists() else "") or r.stderr or r.stdout, "codex login"))
            im = Image.open(f).convert("RGB"); im.load()
        if im.width != im.height: m = max(im.size); sq = Image.new("RGB", (m, m), im.getpixel((2, 2))); sq.paste(im, ((m - im.width) // 2, (m - im.height) // 2)); im = sq
        im = im.resize((1024, 1024), Image.LANCZOS) if im.width != 1024 else im
        Ledger.add(job=job, kind="image", model="codex-imagegen", sec=round(time.time() - t, 1)); log_call("image", prompt, "[ảnh]", job); return im

class DemoProvider:
    """Chạy thử giao diện khi chưa có key. Hình là khối vẽ bằng code, KHÔNG phải kết quả AI."""
    name = "demo"
    def status(self): return [{"name": "Chế độ chạy thử (hình mẫu, không gọi AI)", "ok": True, "hint": ""}]
    def json(self, system, user, job=None, image=None, kind="text"):
        if kind == "title": return {}
        if kind == "inspect": return {"ok": True, "issues": []}
        if kind == "components": return {"components": [{"name": f"Mảng {i}", "desc": "block"} for i in range(1, 5)]}
        if kind == "arrange": return {"name": "Cách xếp mẫu", "why": "", "names": {}, "parts": [{"n": 1, "x": 430, "y": 850, "w": 420}, {"n": 2, "x": 700, "y": 700, "w": 200}, {"n": 3, "x": 150, "y": 1000, "w": 180}, {"n": 4, "x": 640, "y": 960, "w": 160}]}
        q = max(re.findall(r"[^\n]{40,160}", user.split("NỘI DUNG:")[-1]) or [""], key=len)
        return {"summary": "Bản chạy thử, chưa phân tích thật.", "concepts": [{"name": f"Ý tưởng mẫu {i+1}", "idea": "Hình mẫu để thử giao diện", "evidence": q, "page": 0, "scene": "demo", "objects": ["khối A", "khối B"]} for i in range(3)]}
    def generate(self, prompt, key_rgb, refs=(), job=None):
        im = Image.new("RGB", (1024, 1024), key_rgb); d = ImageDraw.Draw(im)
        def cube(cx, cy, r, h, c):
            k = r * .58; sh = lambda f: tuple(int(v * f) for v in c)
            d.polygon([(cx - r, cy), (cx, cy + k), (cx, cy + k + h), (cx - r, cy + h)], fill=sh(.8)); d.polygon([(cx + r, cy), (cx, cy + k), (cx, cy + k + h), (cx + r, cy + h)], fill=sh(.6)); d.polygon([(cx, cy - k), (cx + r, cy), (cx, cy + k), (cx - r, cy)], fill=c)
        if "COMPONENT SHEET" in prompt:
            for x, y, r, h, c in ((300, 300, 230, 60, (240, 238, 230)), (760, 260, 130, 90, (246, 190, 60)), (260, 760, 120, 50, (120, 190, 230)), (740, 740, 110, 130, (250, 250, 250))): cube(x, y, r, h, c)
            return im
        if "ONE new separate piece" in prompt: cube(512, 460, 330, 160, (230, 110, 90)); return im
        cube(512, 560, 420, 70, (240, 238, 230))
        for x, y, h in ((330, 440, 120), (560, 330, 220), (690, 500, 90), (480, 560, 60)): cube(x, y, 80, h, (246, 190, 60))
        return im

def get(): return {"cli": CliProvider, "demo": DemoProvider}[os.getenv("PROVIDER", "cli")]()
