# ZIM Cover Studio (bản CLI)

Đưa PDF bản đọc thử của sách vào, hệ thống đọc nội dung, tìm ý tưởng, vẽ hình, ghép chữ và logo, tự kiểm tra rồi xuất PNG 1240×1754.

Bản này **không cần API key**. Nó gọi Claude Code và Codex CLI đã đăng nhập sẵn trên máy người dùng, nên dùng hạn mức gói Claude và ChatGPT của chính người đó. Bản chạy bằng API key, dùng cho máy chủ, ở repo `zim-cover-api`.

## Cài đặt và chạy

Cần Linux hoặc macOS, có Node.js và uv, một gói Claude trả phí và một gói ChatGPT trả phí.

```bash
./setup.sh    # một lần: cài hai CLI nếu thiếu, mở trình duyệt để đăng nhập
./run.sh      # mở http://localhost:8001
```

Chưa có tài khoản: đặt `PROVIDER=demo` trong `.env` để thử giao diện với hình mẫu, không gọi AI.

Chỉ có gói ChatGPT: đặt `TEXT_ENGINE=codex` trong `.env`, Codex sẽ làm cả phần chữ lẫn phần hình và không gọi Claude.

## Mỗi người một tài khoản

- Ứng dụng chỉ mở trên máy đang chạy (127.0.0.1). Đừng đưa lên máy chủ hay cho nhiều người dùng chung một tài khoản: gói tháng dành cho cá nhân, muốn phục vụ nhiều người thì dùng bản API.
- Ứng dụng không có nút đăng nhập và không đọc hay lưu token. Việc đăng nhập do CLI chính thức làm.
- Các biến `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `CODEX_API_KEY` bị gỡ khi gọi CLI, để không vô tình bị tính tiền API.

## Sơ đồ

```mermaid
flowchart LR
  U[Trình duyệt] --> W
  subgraph PC[Máy người dùng]
    W[FastAPI + giao diện] --> R[Đọc PDF, tự loại trang bìa] --> Q[Hàng đợi]
    F[(references/ loại bìa cuốn đang làm)] --> Q
    Q --> CC[claude -p, không cấp công cụ nào]
    Q --> CX[codex exec, sandbox trong thư mục tạm]
    CX --> K[Tách nền, tách mảng] --> C[Dựng bìa bằng code]
    B[(brand/ logo, font, màu)] --> C --> T[Kiểm tra: OCR, tương phản, chồng lấn] --> D[(data/)] --> W
  end
  CC -.->|chữ trong sách| A[Anthropic]
  CX -.->|prompt + ảnh mẫu| O[OpenAI]
```

## Khác bản API ở đâu

Chỉ `app/providers.py`, phần cài đặt và vài dòng chữ trên giao diện. Dựng bìa, ghép mảng, kiểm tra chất lượng và prompt giống nhau.

- `data/runs.jsonl`: prompt và kết quả từng lần gọi. `data/ledger.jsonl`: thời gian từng lượt; `usd_equiv` là giá API tương đương do Claude Code ước tính, không phải tiền bị trừ.
- `MAX_IMAGES_PER_DAY`: giới hạn số hình mỗi ngày để không dùng hết hạn mức gói ChatGPT.
- Kiểm thử: `tests/test_book.py`, `tests/e2e_parts.py`, `tools/eval_qc.py`.

## Số đo thực tế (31/12/2026, mỗi ô chỉ 1 lượt nên chỉ để tham khảo)

| | Bản API (DeepSeek + gpt-image-2) | Claude Code + Codex | Chỉ Codex |
|---|---|---|---|
| Sách 2, vẽ liền, 1 phương án | 73 giây | 78 giây | 91 giây |
| Sách 1, ghép mảng, 1 phương án | 64 giây | 110 giây | 139 giây |
| Tiền mỗi phương án | khoảng $0.07 | trong gói tháng | trong gói tháng |

Các lượt CLI có lúc chạy song song với lượt khác nên có thể chậm hơn thực tế. Bìa mẫu nằm trong `samples/`.

## Nhận diện tiêu đề khi tải file

AI đọc tối đa 6 trang đầu (đã bỏ trang bìa) và điền 4 dòng chữ, kèm một câu nói rõ dựa vào đâu. Kỳ phát hành chỉ được điền khi tháng-năm đó có thật trong các trang AI đã đọc; không có thì để trống cho người dùng nhập. AI lỗi thì quay về cách đếm từ khoá. Prompt: `prompts/title.md`.
