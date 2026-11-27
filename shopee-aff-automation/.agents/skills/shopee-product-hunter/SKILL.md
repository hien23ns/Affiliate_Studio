---
name: shopee-product-hunter
description: AI Agent Skill chuyên trách tìm kiếm, phân tích và săn sản phẩm Shopee Affiliate tiềm năng cao, tự động lọc sản phẩm theo hoa hồng, giải mã link Shopee rút gọn và tạo link tracking subIds cho video.
---

# Shopee Product Hunter Skill

Kỹ năng này trao quyền cho AI Agent tự động khảo sát, đánh giá và tuyển chọn các sản phẩm dẫn đầu thị trường trên sàn thương mại điện tử Shopee thông qua Shopee Affiliate Open API, giải mã link rút gọn trực tiếp từ người dùng, hoặc tập dữ liệu mô phỏng chuẩn xác.

## 1. Mục tiêu và Tiêu chí Tuyển chọn (Selection Criteria)
Agent áp dụng bộ lọc định lượng nghiêm ngặt trước khi đề xuất bất kỳ sản phẩm nào vào phễu sản xuất video:
- **Tỷ lệ hoa hồng (Commission Rate):** $\ge 8\%$ (`commissionRate >= 0.08`). Ưu tiên các sản phẩm có hoa hồng từ $10\% - 20\%$.
- **Đánh giá chất lượng (Rating Star):** $\ge 4.8 / 5.0$ sao từ người mua thực tế để bảo đảm uy tín thương hiệu và giảm thiểu hoàn trả.
- **Doanh số tích lũy (Sales Volume):** $\ge 300$ đơn đã bán thành công (chứng minh sản phẩm có nhu cầu thực tế và đang có đà tăng trưởng).
- **Tránh trùng lặp (De-duplication):** Luôn đối chiếu `itemId` với tệp lưu trữ lịch sử `processed_items.json`. Bỏ qua tuyệt đối các sản phẩm đã sản xuất trong vòng 30 ngày qua.

## 2. Công thức chấm điểm sản phẩm (Product Scoring Formula)
Khi có nhiều sản phẩm thỏa mãn tiêu chí, tính điểm ưu tiên (Score) theo công thức trọng số:
$$\text{Score} = (\text{commissionRate} \times 100 \times 0.4) + (\text{ratingStar} \times 10 \times 0.3) + \left(\min\left(\frac{\text{sales}}{100}, 50\right) \times 0.3\right)$$

Sắp xếp danh sách giảm dần theo $\text{Score}$ và chọn sản phẩm đứng đầu.

## 3. Khả năng Bóc tách & Giải mã Link (Link Resolver)
Khi người dùng gửi link trực tiếp (dạng `vn.shp.ee/...`, `shope.ee/...`, hoặc `shopee.vn/...`):
- Tự động theo dõi chuyển hướng (Redirects) để trích xuất `itemId` và `shopId`.
- Tự động gọi mutation `generateShortLink` gắn `subIds: ["telegram_bot"]` để tạo link liên kết cá nhân hóa.
- Tự động bóc tách tên sản phẩm từ URL slug và làm giàu thông tin cho bước viết kịch bản.

## 4. Quy trình Thực thi (Workflow Steps)
1. **Kiểm tra Môi trường:**
   - Đọc biến môi trường `SHOPEE_APP_ID` và `SHOPEE_SECRET`.
   - Nếu thiếu thông tin xác thực hoặc có cờ `--mock`, kích hoạt chế độ **Fallback Mode** đọc dữ liệu từ `sample_products.json`.
2. **Ký số bảo mật Open API:**
   - Tạo chữ ký bảo mật SHA256 chuẩn:
     $$\text{Signature} = \text{SHA256}(\text{AppId} + \text{Timestamp} + \text{CompactPayloadJSON} + \text{Secret})$$
   - Đính kèm Header `Authorization: SHA256 Credential={AppId}, Timestamp={Timestamp}, Signature={Signature}`.
3. **Truy vấn danh mục sản phẩm:**
   - Thực hiện GraphQL query `productOfferV2` theo danh sách từ khóa chiến lược hoặc lệnh `/hunt <keyword>`.
4. **Tạo Short Link Tracking:**
   - Thực hiện mutation `generateShortLink` gắn kèm mảng `subIds: ["shopee_video_ai"]` hoặc `["telegram_bot"]`.
   - Lưu trữ link rút gọn vào đối tượng kết quả.

## 5. Xử lý Lỗi và Phục hồi (Error Handling & Recovery)
- **Lỗi Signature Invalid (Mã lỗi 401/403):** Kiểm tra lại thứ tự ghép chuỗi SHA256 và định dạng Timestamp (Unix timestamp dạng giây). Đảm bảo payload JSON dùng định dạng không khoảng trắng (`separators=(',', ':')`).
- **Lỗi Hết Hạn Quota hoặc Rate Limit (Mã lỗi 429):** Tạm dừng luồng 3 giây và tự động chuyển sang chế độ `sample_products.json` để duy trì đường ống tự động không bị gián đoạn.
- **Không tìm thấy sản phẩm mới chưa xử lý:** Mở rộng danh sách từ khóa tìm kiếm sang các ngách phụ cận hoặc xóa sản phẩm cũ nhất trong `processed_items.json`.
