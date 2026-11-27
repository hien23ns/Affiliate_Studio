# 🚀 Shopee Affiliate Autonomous Video Engine

Hệ thống tự động hóa toàn diện quy trình Shopee Affiliate: Từ khâu săn deal hoa hồng cao, bóc tách link sản phẩm, tải video review Douyin/TikTok, viết kịch bản AI tối ưu chuyển đổi, dựng video dọc (9:16) chuẩn thuật toán Shopee Video, đến điều khiển tương tác 2 chiều qua Telegram Bot.

> **Đặc điểm nổi bật:** Cực nhẹ, **không sử dụng MoviePy hay các thư viện render nặng**, chỉ dùng FFmpeg thuần, yt-dlp và Edge-TTS. Hoạt động mượt mà cả trên máy tính cá nhân (Windows/macOS) lẫn runner Ubuntu của GitHub Actions.

---

## 📁 Cấu Trúc Dự Án

```text
shopee-aff-automation/
├── .agents/
│   └── skills/
│       ├── shopee-product-hunter/
│       │   └── SKILL.md            <-- Hướng dẫn Agent săn deal, lọc & tính điểm hoa hồng
│       └── aff-video-builder/
│           └── SKILL.md            <-- Hướng dẫn Agent kiểm thử video, subtitle & anti-reup
├── .github/
│   └── workflows/
│       └── daily_aff_pipeline.yml  <-- Lập lịch tự động chạy 10:00 & 19:00 VN (03:00 & 12:00 UTC)
├── src/
│   ├── hunt_products.py            <-- Open API SHA256, GraphQL query, giải mã link Shopee
│   ├── media_fetcher.py            <-- yt-dlp tải video Douyin/TikTok & tải ảnh Shopee
│   ├── script_generator.py         <-- Gemini 2.5 Flash + Fallback Script + Sanitize TTS tiếng Việt
│   ├── video_builder.py            <-- Pure FFmpeg Video Mashup, Ken Burns, Safe-Zone Hardsub
│   ├── telegram_notifier.py        <-- Đóng gói video, gửi Telegram & lưu lịch sử trùng lặp
│   └── telegram_bot_listener.py    <-- Bot Telegram điều khiển 2 chiều trên điện thoại
├── assets/
│   ├── bgm/                        <-- Thư mục chứa nhạc nền .mp3 (tự động loop volume=0.12)
│   └── raw/
│       ├── images/                 <-- Thư mục chứa ảnh sản phẩm tải về
│       └── videos/                 <-- Thư mục chứa video Douyin/TikTok tải về
├── output/                         <-- Lưu video thành phẩm (.mp4)
├── manual_links.txt                <-- Danh sách link video thủ công
├── processed_items.json            <-- Tránh làm trùng sản phẩm đã đăng
├── sample_products.json            <-- 3 sản phẩm mẫu thực tế có ảnh hoạt động thật để test
├── main.py                         <-- Entrypoint CLI & Bot dispatcher
├── requirements.txt                <-- Danh sách thư viện Python siêu nhẹ
├── .env.example                    <-- Mẫu biến môi trường bảo mật
└── README.md                       <-- Tài liệu hướng dẫn sử dụng
```

---

## ⚡ Cài Đặt & Khởi Động Nhanh

### 1. Yêu cầu môi trường
- Python 3.10+
- FFmpeg đã có trong `PATH` hệ thống
- `yt-dlp` (tự động cài qua requirements)

### 2. Cài đặt thư viện
```bash
cd shopee-aff-automation
pip install -r requirements.txt
```

### 3. Cấu hình biến môi trường
Tạo file `.env` từ `.env.example`:
```bash
cp .env.example .env
```
Điền các thông tin:
- `SHOPEE_APP_ID` & `SHOPEE_SECRET` (Lấy từ Shopee Affiliate Open Platform)
- `GEMINI_API_KEY` (Lấy từ Google AI Studio)
- `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID` (Tạo bot qua `@BotFather` và lấy ID qua `@userinfobot`)

---

## 📱 Điều Khiển Tương Tác Qua Telegram Bot (Trên Điện Thoại)

Khởi động Bot với lệnh:
```bash
python main.py --bot
```

### Các tính năng trực tiếp trong chat Telegram:
1. **Săn deal hoa hồng cao:**
   - Gõ: `/hunt cáp sạc` hoặc `/hunt đồ gia dụng`
   - Bot trả về Top 5 deal hoa hồng tốt nhất kèm nút bấm tạo video ngay.
2. **Dựng video theo mã sản phẩm:**
   - Gõ: `/make <item_id>` (Ví dụ: `/make 19830192842`)
3. **Chế độ Tự Động Nhận Diện (Dành cho Creator lướt Shopee & Douyin):**
   - Đang lướt Shopee thấy sản phẩm ngon $\rightarrow$ Copy Link.
   - Lướt Douyin / TikTok thấy 1-2 clip review hay $\rightarrow$ Copy Link.
   - Nhắn vào khung chat Telegram:
     ```text
     https://vn.shp.ee/link-san-pham
     https://v.douyin.com/link-video-1/
     https://v.douyin.com/link-video-2/
     ```
   - **Chỉ 30-45 giây sau**, Bot trả về video MP4 hoàn chỉnh (cắt ghép mashup 3.5s, lật chống re-up, lồng tiếng Edge-TTS mượt mà, phụ đề vàng chuẩn vùng an toàn Shopee Video) kèm sẵn Caption SEO và Link Affiliate rút gọn.

---

## 💻 Chạy Tự Động Qua Dòng Lệnh (CLI)

- **Chế độ Test Mock (Không cần API key):**
  ```bash
  python main.py --mock
  ```
- **Chạy trực tiếp với từ khóa:**
  ```bash
  python main.py --keyword "phụ kiện công nghệ"
  ```
- **Dựng video cho 1 link Shopee cụ thể qua CLI:**
  ```bash
  python main.py --url "https://vn.shp.ee/example"
  ```

---

## 🔄 Lập Lịch Tự Động Với GitHub Actions

Quy trình trong `.github/workflows/daily_aff_pipeline.yml` được cấu hình tự động chạy vào **10:00 và 19:00 hàng ngày (Giờ Việt Nam)**:
1. Cài đặt FFmpeg trên Ubuntu runner.
2. Săn sản phẩm đạt chuẩn ($>8\%$ hoa hồng, $>4.8$ sao, $>300$ lượt bán).
3. Dựng video và tự động gửi video về Telegram của bạn.
4. Tự động commit `processed_items.json` để không bao giờ bị trùng sản phẩm.
