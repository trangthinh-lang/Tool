# Python Code Converter — VietOps / Vercel

Microservice chuyển mã Python sang JavaScript bằng bộ chuyển đổi cơ bản, và
sang nhiều ngôn ngữ qua thư viện py2many; có giao diện `/ui` để nhúng qua
VietOps `EMBED_PROXY`.

## Deploy lên Vercel

### Tự động deploy từ GitHub

Vercel Git Integration tự triển khai khi có push và tạo Preview Deploy cho Pull
Request; không cần GitHub Actions workflow hoặc Vercel token trong GitHub.

1. Đẩy dự án lên GitHub, rồi trên Vercel chọn **Add New → Project** và import
   repository.
2. Trong **Project → Settings → Git**, đặt production branch là `main`. Push
   lên `main` sẽ tạo Production Deploy; Pull Request sẽ tạo Preview Deploy.
3. Trong **Project → Settings → Environment Variables**, đặt
   `VIETOPS_SHARED_SECRET` và tùy chọn `VIETOPS_TOOL_SLUG`. Để shared secret
   chỉ trong Vercel, không commit vào repository hoặc đưa vào GitHub Actions.
4. Sau khi thay đổi Environment Variables, redeploy để áp dụng.

### Cấu hình Vercel

Trong **Vercel → Project → Settings → Environment Variables**, đặt
`VIETOPS_SHARED_SECRET` (và `VIETOPS_TOOL_SLUG` nếu slug khác
`python-code-converter`). Không commit secret vào GitHub. Vercel rewrite `/`
và `/ui` tới giao diện trên Python Function `/api`; các API được phục vụ tại
`/health`, `/v1/execute` và `/ui/api/convert`.

Trong VietOps cấu hình Health Endpoint `/health`, Execute Endpoint
`/v1/execute`, `uiPath` `/ui`, và bật `FORM_API` cùng `EMBED_PROXY`.

py2many được cài từ [requirements.txt](./requirements.txt). Khi chạy cục bộ,
cài dependency bằng `pip install -r requirements.txt`. Chương trình hỗ trợ
C++, Rust, Go, Julia, Kotlin, Nim, Dart, D, V, Lean, Mojo, Zig và SMT. Mức độ
hỗ trợ khác nhau theo ngôn ngữ; một số đích đang thử nghiệm. JavaScript vẫn
dùng bộ chuyển đổi cơ bản riêng. Giao diện dùng CodeMirror 5 từ cdnjs để tô
màu cú pháp và hiển thị số dòng trong editor.

Chạy từ command line:

```text
python Tool.py input.py --target cpp
python Tool.py input.py --target js --output output.js
python Tool.py input.py --target rust
```

## API VietOps

`GET /health` xác thực chữ ký `sha256=` cộng với HMAC-SHA256 của
`timestamp + ".health"`. `POST /v1/execute` xác thực HMAC-SHA256 của
`timestamp + "." + rawBody`. Cả hai dùng `VIETOPS_SHARED_SECRET` làm khóa
và yêu cầu header `X-VietOps-Timestamp` cùng `X-VietOps-Signature`.
Health check cũng yêu cầu `X-VietOps-Health-Check: 1`. Timestamp quá 5 phút sẽ
bị từ chối.

Giao diện `/ui` gửi yêu cầu đến `/ui/api/convert`. Endpoint giao diện chỉ chấp
nhận request đi qua VietOps Embed Proxy, với `X-VietOps-Proxy: 1` và chữ ký
`X-VietOps-Proxy-Signature` trên
`timestamp.slug.userId-or-guest.userEmail`. Nếu gateway gửi
`X-VietOps-Tool-Slug`, chữ ký dùng slug đó; nếu không, dùng
`VIETOPS_TOOL_SLUG`. Đặt `uiPath` là `/ui` và bật `EMBED_PROXY` cho tool trong
VietOps. Không đưa shared secret vào trình duyệt.

Body ví dụ:

```json
{
  "action": "convert",
  "input": {
    "code": "name = \"VietOps\"\nprint(name)",
    "target": "js"
  }
}
```

`input.target` nhận `js` hoặc một trong các ngôn ngữ py2many được liệt kê ở
trên. Các cú pháp không được ngôn ngữ đích hỗ trợ trả về bằng HTTP 422; không
có lời gọi AI hoặc dịch vụ chuyển đổi bên ngoài.
