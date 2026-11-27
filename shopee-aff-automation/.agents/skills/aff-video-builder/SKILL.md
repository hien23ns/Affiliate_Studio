---
name: aff-video-builder
description: AI Agent Skill chuyên trách chuyển đổi dữ liệu sản phẩm thành video ngắn dọc 9:16 chất lượng cao, tích hợp Video Mashup Douyin/TikTok, kịch bản bán hàng hấp dẫn, giọng đọc AI Edge-TTS mượt mà, và hardsub an toàn chuẩn Shopee Video.
---

# Affiliate Video Builder Skill

Kỹ năng này hướng dẫn AI Agent vận hành quy trình tự động hóa sản xuất video ngắn đạt tiêu chuẩn khắt khe của thuật toán Shopee Video / TikTok, tối ưu hóa tỷ lệ giữ chân người xem (Retention Rate) và chuyển đổi đơn hàng (Click-Through Rate).

## 1. Yêu cầu Cốt lõi về Kiến trúc & Hiệu năng
- **Nguyên tắc "Cực nhẹ" (Ultra-Lightweight):** Không phụ thuộc vào các thư viện đồ họa cồng kềnh như MoviePy, OpenCV hay PyAV. Chỉ sử dụng:
  - **FFmpeg thuần:** Điều khiển thông qua `subprocess.run` với các bộ lọc tối ưu hóa CPU (`scale`, `crop`, `zoompan`, `amix`, `subtitles`).
  - **Edge-TTS:** Công nghệ Text-to-Speech nơ-ron từ Microsoft hoàn toàn miễn phí, hỗ trợ `gTTS` làm tầng bảo vệ dự phòng.
  - **yt-dlp:** Tải video gốc không logo đa nền tảng (Douyin, TikTok, Shopee).

## 2. Quy chuẩn Kịch bản Bán hàng (Sales Script Standard)
Kịch bản được tạo bằng Gemini API (`gemini-2.5-flash`) phải tuyệt đối tuân thủ cấu trúc 3 phần:
1. **0 - 3 giây đầu (The Hook):** Câu mở đầu đánh thẳng vào vấn đề bức xúc hoặc sự tò mò cao độ. CẤM các câu sáo rỗng như "Nếu bạn đang tìm kiếm...".
2. **Phần thân (Key Value):** Trình bày súc tích từ 2 đến 3 tính năng/lợi ích đắt giá nhất.
3. **Cuối video (Action Trigger):** Lời kêu gọi hành động (CTA) dứt khoát: "Bấm ngay vào biểu tượng giỏ hàng ở góc trái màn hình để nhận ưu đãi trợ giá Shopee Video ngay hôm nay nhé!"
- **Độ dài tối ưu:** 70 đến 90 từ tiếng Việt (tương đương 25 – 35 giây khi đọc với tốc độ $+10\%$).
- **Chuẩn hóa Ngữ âm (TTS Normalization):** Tự động chuyển đổi các thuật ngữ tiếng Anh sang phiên âm Việt dễ đọc (`Type C` $\rightarrow$ `Tai xi`, `Lightning` $\rightarrow$ `Lai ning`, `Bluetooth` $\rightarrow$ `Bờ lu tút`, `%` $\rightarrow$ `phần trăm`, `65W` $\rightarrow$ `65 Oát`).

## 3. Chế độ Video Mashup (Ưu tiên số 1)
Nếu có video tải về từ Douyin/TikTok:
- Tự động cắt từng video thành các phân đoạn ngắn 3.5 giây.
- Xáo trộn ngẫu nhiên thứ tự cảnh để nhịp video liên tục thay đổi hấp dẫn.
- Tắt âm thanh gốc (`-an`).
- Biến đổi chống Re-up: Lật ngang (`hflip`), phóng to nhẹ $1.08\times$ crop về chuẩn dọc $1080\times 1920$, tăng tốc độ `setpts=0.96*PTS`.
- Nối các phân đoạn lại khớp hoàn hảo với thời lượng file lồng tiếng `voice.mp3`.

## 4. Chế độ Ảnh động (Fallback Slideshow)
Nếu chỉ có ảnh sản phẩm:
- Thời lượng mỗi ảnh tối đa $3.5$ giây, lặp vòng tròn liên tục (không bao giờ để 1 ảnh đứng yên quá 4 giây).
- Áp dụng hiệu ứng Ken Burns xen kẽ mượt mà giữa phóng to (`zoom-in`) và thu nhỏ (`zoom-out`).

## 5. Quy chuẩn Phụ đề Hardsub Vùng An Toàn (Shopee Safe Zone)
- **Định dạng chữ:** Font Arial/Bold, Size 18, Chữ màu vàng rực (`PrimaryColour=&H0000FFFF&`), viền đen dày (`OutlineColour=&H00000000&`), nền hộp mờ (`BackColour=&H80000000&`), `BorderStyle=3`.
- **Vị trí An Toàn:** Căn giữa `Alignment=2`, cách đáy $380\text{px}$ (`MarginV=380`) để tuyệt đối không bị che khuất bởi giỏ hàng góc trái, tên sản phẩm và thanh điều hướng của Shopee Video.
- **Tương thích Windows & Linux:** Tuyệt đối không truyền đường dẫn tuyệt đối chứa ổ đĩa `E:\...` vào filter `subtitles=`. Luôn thực thi FFmpeg với `cwd=temp_dir` và đường dẫn file phụ đề tương đối `subtitles=subs.srt`.

## 6. Trộn Nhạc Nền (BGM Mixing)
- Tự động lấy ngẫu nhiên 1 file `.mp3` trong `assets/bgm/`.
- Lặp vô tận và hòa trộn với giọng đọc ở mức âm lượng $12\%$ (`volume=0.12`).
