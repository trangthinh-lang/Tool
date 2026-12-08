# Python Code Converter — VietOps / Vercel

Microservice offline chuyển một tập cú pháp Python cơ bản sang C++ hoặc
JavaScript. API nhận yêu cầu VietOps tại `POST /v1/execute`; health check ở
`GET /health`.

## Deploy lên Vercel

1. Import thư mục dự án này vào Vercel.
2. Thêm Environment Variable `VIETOPS_SHARED_SECRET` với shared secret được
   cấp khi đăng ký tool VietOps. Không đưa secret vào mã nguồn.
3. Có thể đặt `VIETOPS_TOOL_SLUG` nếu slug đăng ký khác
   `python-code-converter`.
4. Deploy. Hai URL công khai là `/health` và `/v1/execute`; Vercel rewrite chúng
   tới Python Function `/api`.

Không cần cài package bên ngoài. Chương trình chuyển đổi cũng có thể chạy từ
command line:

```text
python Tool.py input.py --target cpp
python Tool.py input.py --target js --output output.js
```

## API VietOps

`GET /health` xác thực chữ ký `sha256=` cộng với HMAC-SHA256 của
`timestamp + ".health"`. `POST /v1/execute` xác thực HMAC-SHA256 của
`timestamp + "." + rawBody`. Cả hai dùng `VIETOPS_SHARED_SECRET` làm khóa
và yêu cầu header `X-VietOps-Timestamp` cùng `X-VietOps-Signature`.
Health check cũng yêu cầu `X-VietOps-Health-Check: 1`. Timestamp quá 5 phút sẽ
bị từ chối.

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

`input.target` nhận `cpp` hoặc `js`. Các cú pháp Python ngoài tập hỗ trợ được
trả về bằng HTTP 422; không có lời gọi AI hoặc dịch vụ chuyển đổi bên ngoài.
Mã C++ sinh ra dùng cú pháp C++20.
