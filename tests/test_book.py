"""PDF có bìa thì loại đúng trang bìa; PDF không bìa thì không mất trang nào. Chạy: python tests/test_book.py file1.pdf ..."""
import sys, io, pathlib, tempfile; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import pypdfium2 as p; from app import book
for f in sys.argv[1:]:
    raw = pathlib.Path(f).read_bytes(); src = p.PdfDocument(raw); new = p.PdfDocument.new(); new.import_pages(src, list(range(1, len(src)))); b = io.BytesIO(); new.save(b)
    with tempfile.TemporaryDirectory() as t: a, c = [book.read_pdf(x, pathlib.Path(t)) for x in (raw, b.getvalue())]
    print(pathlib.Path(f).name, "| có bìa: loại", a["removed"], "| không bìa: loại", c["removed"], "| đoán:", book.guess(a["pages"]))
    assert a["removed"] == [1] and c["removed"] == [], f
    assert [x["text"] for x in a["pages"]] == [x["text"] for x in c["pages"]], "nội dung hai bản phải giống nhau"
print("OK")
