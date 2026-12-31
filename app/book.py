"""Nhận sách từ file PDF. Trang bìa (nếu có) bị bỏ NGAY TẠI ĐÂY, trước khi ghi đĩa."""
import re, io, threading
import numpy as np, pypdfium2 as pdfium

_pdf = threading.Lock()  # pdfium không an toàn đa luồng
BOILER = ("GIÁO DỤC CÁ NHÂN HÓA TẠI ZIM", "/zi:/ là phiên âm")

def parse_title(t):
    """'IELTS Writing Task 2 Analysis November 2026 - ... tháng 11/2026' -> các dòng chữ trên bìa."""
    head = t.split(" - ")[0]; m = re.search(r"tháng\s*(\d{1,2})\s*/\s*(\d{4})", t)
    issue = f"{int(m[1])}-{m[2]}" if m else ""
    series = "speaking" if "Speaking" in head else "writing-task-1" if "Task 1" in head else "writing-task-2" if "Task 2" in head else ""
    if series: return {"title": "IELTS", "sub1": {"speaking": "Speaking", "writing-task-1": "Writing Task 1", "writing-task-2": "Writing Task 2"}[series], "sub2": "Analysis", "issue": issue}, series
    w = head.split(); return {"title": w[0] if w else "", "sub1": " ".join(w[1:4]), "sub2": " ".join(w[4:8]), "issue": issue}, series

def guess(pages):
    """Đoán bộ sách và kỳ từ các trang ruột khi chỉ có PDF. Người dùng xác nhận lại trên giao diện."""
    t = "\n".join(p["text"] for p in pages if p["used"]); n = {k: len(re.findall(r, t, re.I)) for k, r in {"Speaking": r"\bSpeaking\b", "Writing Task 1": r"\bTask\s*1\b", "Writing Task 2": r"\bTask\s*2\b"}.items()}
    s = max(n, key=n.get); d = re.findall(r"\b(1[0-2]|0?[1-9])\s*/\s*(20\d\d)\b", t)
    m = max(set(d), key=d.count) if d else None
    return f"IELTS {s} Analysis" + (f" - tháng {int(m[0])}/{m[1]}" if m else "") if n[s] else ""

MONTHS = "january february march april may june july august september october november december".split()
def has_issue(text, issue):
    """Kỳ 'tháng-năm' có được ghi trong nội dung không, theo các cách viết thường gặp."""
    m, y = issue.split("-"); return bool(re.search(rf"(?<!\d)0?{m}\s*[-/.]\s*{y}|tháng\s*0?{m}\s*(năm|[-/,])?\s*{y}|{MONTHS[int(m) - 1]}\w*,?\s*{y}", text, re.I))

def is_cover(im, text):
    """Trang bìa: ít chữ và phần lớn mặt giấy phủ màu. Trang ruột dù ít chữ vẫn có nền trắng."""
    a = np.asarray(im.resize((60, 85))).astype(int); coloured = ((a.min(2) < 235)).mean()
    return len(re.sub(r"\s", "", text)) < 250 and coloured > .5

def read_pdf(data, thumbs_dir):
    """Trả về các trang nội dung. Trang bìa không được giữ chữ, không được lưu ảnh. PDF không có bìa thì giữ nguyên mọi trang."""
    if not data.startswith(b"%PDF"): raise ValueError("File không phải PDF")
    pages, removed = [], []
    with _pdf:
        try: d = pdfium.PdfDocument(io.BytesIO(data))
        except pdfium.PdfiumError: raise ValueError("Không mở được PDF (file hỏng hoặc có mật khẩu)")
        n = len(d)
        for i in range(n):
            pg = d[i]; tx = pg.get_textpage().get_text_bounded().replace("\r", ""); im = pg.render(scale=.45).to_pil().convert("RGB")
            if is_cover(im, tx): removed.append(i + 1); continue
            tx = re.sub(r"[.…]{4,}", " ", tx).strip(); skip = any(b in tx for b in BOILER) or len(tx) < 40
            pages.append({"n": i + 1, "text": tx, "used": not skip}); im.save(thumbs_dir / f"p{i+1}.jpg", quality=75)
        d.close()
    if not any(p["used"] for p in pages): raise ValueError("Không đọc được chữ nào trong PDF. File có thể là bản scan; hãy xuất lại PDF có chữ.")
    return {"total": n, "removed": removed, "pages": pages}

def used_text(book, limit=26000):
    return "\n\n".join(f"[trang {p['n']}]\n{p['text']}" for p in book["pages"] if p["used"])[:limit]
