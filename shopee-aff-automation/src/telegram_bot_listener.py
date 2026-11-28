import os
import re
import io
import csv
import time
import socket
import threading
import logging
from typing import List, Optional, Any
from http.server import HTTPServer, BaseHTTPRequestHandler
import requests
import telebot
from telebot import apihelper
from dotenv import load_dotenv

# Set explicit global socket timeout to prevent SSL write timeouts on mobile network uploads
socket.setdefaulttimeout(300)

# Extend network timeouts to prevent 'write operation timed out' on 5MB+ MP4 uploads
apihelper.CONNECT_TIMEOUT = 120
apihelper.READ_TIMEOUT = 600
apihelper.RETRY_ON_ERROR = True
apihelper.RETRY_ENGINE = 1

from src.hunt_products import ShopeeHunter
from src.media_fetcher import MediaFetcher
from src.script_generator import ScriptGenerator
from src.video_builder import VideoBuilder
from src.telegram_notifier import TelegramNotifier

logger = logging.getLogger("TelegramBotListener")

def extract_clean_search_keyword(raw_name: str, gemini_client=None) -> str:
    """
    Extracts a clean, pure Vietnamese product search term from raw CSV shop/product names.
    e.g. 'MDVN1A Phone Case' -> 'ốp lưng iphone chống sốc'
         'BANG BANG BAGS' -> 'túi xách nữ đeo chéo'
         'Ba Kích Tím Quảng Ninh 9' -> 'ba kích tím tươi'
    Uses Gemini API if available, else smart heuristics.
    """
    if gemini_client:
        try:
            prompt = (
                f"Hãy trích xuất tên sản phẩm thuần tiếng Việt ngắn gọn, thông dụng nhất (từ 2 đến 4 từ) "
                f"để tìm kiếm video review trên TikTok/YouTube Shorts từ tên sau: '{raw_name}'. "
                f"Loại bỏ hoàn toàn mã shop, tên shop tiếng Anh, số đuôi như 9, vn, shop... "
                f"Ví dụ: 'MDVN1A Phone Case' -> 'ốp lưng iphone chống sốc', 'BANG BANG BAGS' -> 'túi xách nữ đeo chéo', 'Ba Kích Tím Quảng Ninh 9' -> 'ba kích tím tươi'. "
                f"Chỉ trả về đúng cụm từ khóa tiếng Việt, không kèm giải thích."
            )
            resp = gemini_client.models.generate_content(
                model="gemini-2.5-flash-lite",
                contents=prompt
            )
            kw = resp.text.strip().replace('"', '').replace("'", "").strip()
            if kw and len(kw) < 40 and not any(bad in kw.lower() for bad in ["mdvn", "bang bang", "shop", "vn2"]):
                return kw
        except Exception:
            pass

    name_low = raw_name.lower()
    if any(k in name_low for k in ["phone case", "case", "ốp", "op lung"]):
        return "ốp lưng iphone chống sốc"
    elif any(k in name_low for k in ["ba kích", "bakich"]):
        return "ba kích tím tươi"
    elif any(k in name_low for k in ["bags", "bag", "túi", "balo"]):
        return "túi xách nữ đeo chéo"
    elif any(k in name_low for k in ["kính", "kinh", "eyewear"]):
        return "mắt kính thời trang"
    elif any(k in name_low for k in ["closet", "váy", "đầm"]):
        return "váy đầm thiết kế nữ"
    elif any(k in name_low for k in ["glow_worm", "áo thun"]):
        return "áo thun unisex form rộng"
    elif any(k in name_low for k in ["hobby", "vo tri", "vô tri"]):
        return "mô hình đồ chơi blindbox"
    elif any(k in name_low for k in ["gym", "yoga", "đồ tập"]):
        return "đồ tập gym yoga nữ"
    elif any(k in name_low for k in ["sạc", "cáp"]):
        return "dây cáp sạc nhanh"

    words = raw_name.split(" - ")[0].split(" | ")[0].strip().split()
    clean_words = []
    for w in words:
        w_low = w.lower()
        if re.match(r'^[A-Za-z0-9]{3,}$', w) and (any(c.isdigit() for c in w) or w.isupper()):
            continue
        if re.match(r'^\d+$', w) or '.vn' in w_low or w_low in ['shop', 'store', 'official', 'vip', 'vn']:
            continue
        clean_words.append(w)

    clean_kw = " ".join(clean_words).strip()
    return clean_kw if clean_kw else raw_name[:30]

def start_bot_listener(once: bool = False, session_minutes: int = 0, timeout: int = 10):
    """
    Module 6: Interactive 2-Way Telegram Bot Controller.
    - Security: Authenticates sender against TELEGRAM_CHAT_ID.
    - Continuous Mode: infinity_polling() for real-time local listening.
    - Bot-Once Mode (once=True): Fetches pending updates, processes them sequentially,
      acknowledges read receipt with Telegram (offset=last_id + 1), and exits.
    - Bot-Session Mode (session_minutes > 0): Polls in real time for N minutes then exits cleanly.
      Ideal for GitHub Actions 24/7 automation!
    """
    load_dotenv()
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    authorized_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    if not bot_token or bot_token.lower() == "mock":
        logger.error("❌ TELEGRAM_BOT_TOKEN is not configured in .env! Cannot start bot listener.")
        print("[ERROR] Please provide a valid TELEGRAM_BOT_TOKEN in .env to use the interactive bot.")
        return

    bot = telebot.TeleBot(bot_token, parse_mode="HTML")
    hunter = ShopeeHunter()
    fetcher = MediaFetcher()
    script_gen = ScriptGenerator()
    builder = VideoBuilder()
    notifier = TelegramNotifier(bot_token=bot_token, chat_id=authorized_chat_id)
    pipeline_lock = threading.Lock()

    def is_authorized(message) -> bool:
        """Verifies message is sent by the owner."""
        if not authorized_chat_id:
            return True
        sender_id = str(message.chat.id).strip()
        if sender_id != authorized_chat_id:
            logger.warning(f"Unauthorized access attempt from Chat ID: {sender_id}")
            bot.reply_to(message, "⛔ <i>Bạn không có quyền truy cập bot này!</i>")
            return False
        return True

    def send_video_with_retry(chat_id: Any, video_path: str, caption: str, max_retries: int = 3) -> bool:
        """Sends video to Telegram with automatic retry, direct HTTP POST fallback, and document fallback."""
        v_size_mb = os.path.getsize(video_path) / (1024 * 1024)
        for attempt in range(1, max_retries + 1):
            try:
                logger.info(f"Uploading video to Telegram (attempt {attempt}/{max_retries}, size: {v_size_mb:.2f} MB)...")
                with open(video_path, "rb") as vf:
                    bot.send_video(
                        chat_id,
                        vf,
                        caption=caption,
                        parse_mode="HTML",
                        supports_streaming=True,
                        timeout=300
                    )
                logger.info("Video delivered successfully to Telegram via Bot API!")
                return True
            except Exception as e:
                logger.warning(f"Telegram upload via telebot failed on attempt {attempt}: {e}. Trying direct HTTP fallback...")
                try:
                    # Direct HTTP POST upload fallback via sendVideo
                    with open(video_path, "rb") as vf:
                        direct_url = f"https://api.telegram.org/bot{bot_token}/sendVideo"
                        resp = requests.post(
                            direct_url,
                            data={"chat_id": chat_id, "caption": caption, "parse_mode": "HTML", "supports_streaming": True},
                            files={"video": vf},
                            timeout=(60, 300)
                        )
                    if resp.status_code == 200:
                        logger.info("Video delivered successfully to Telegram via direct HTTP fallback!")
                        return True
                    else:
                        logger.warning(f"Direct HTTP upload returned HTTP {resp.status_code}: {resp.text}")
                except Exception as direct_err:
                    logger.warning(f"Direct HTTP sendVideo error: {direct_err}")

                # Secondary fallback: send as document (bypasses video streaming transcode checks on Telegram servers)
                try:
                    logger.info("Attempting delivery via sendDocument endpoint...")
                    with open(video_path, "rb") as vf:
                        doc_url = f"https://api.telegram.org/bot{bot_token}/sendDocument"
                        resp = requests.post(
                            doc_url,
                            data={"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"},
                            files={"document": vf},
                            timeout=(60, 300)
                        )
                    if resp.status_code == 200:
                        logger.info("Video delivered successfully as document to Telegram!")
                        return True
                    else:
                        logger.warning(f"Direct document upload returned HTTP {resp.status_code}: {resp.text}")
                except Exception as doc_err:
                    logger.warning(f"Direct document fallback error: {doc_err}")

                if attempt < max_retries:
                    time.sleep(3)
                else:
                    raise e
        return False

    @bot.message_handler(commands=["start", "help"])
    def handle_help(message):
        if not is_authorized(message):
            return

        guide_text = (
            "🤖 <b>SHOPEE AFFILIATE AUTOMATION BOT (PRO)</b>\n\n"
            "Chào bạn! Dưới đây là các tính năng điều khiển tự động:\n\n"
            "<b>1. Tự Động Săn Video & Dựng Hoàn Chỉnh (Khuyên Dùng):</b>\n"
            "👉 <code>/auto &lt;từ khóa sản phẩm&gt;</code>\n"
            "<i>Ví dụ: <code>/auto quạt mini cầm tay</code> hoặc <code>/auto nồi chiên không dầu</code></i>\n"
            "⚡ Bot tự động săn video review viral, viết kịch bản, tạo Caption & Hashtag riêng và render video 9:16!\n\n"
            "<b>2. Nạp Sản Phẩm Hàng Loạt Qua File CSV:</b>\n"
            "• Đính kèm gửi file <code>.csv</code> xuất từ Shopee Affiliate Portal vào đây.\n"
            "⚡ Bot tự lọc Top 3 sản phẩm có hoa hồng cao nhất và tự động săn video, dựng video lần lượt!\n\n"
            "<b>3. Săn Deal & Dựng Theo Mã:</b>\n"
            "👉 <code>/hunt &lt;từ khóa&gt;</code> (Tìm sản phẩm hoa hồng cao)\n"
            "👉 <code>/make &lt;item_id&gt;</code> (Dựng video theo mã sản phẩm)\n\n"
            "<b>4. Dựng Video Theo Link Shopee & TikTok Cụ Thể:</b>\n"
            "• Gửi 1 link Shopee + 1 link video TikTok/Douyin (kèm tên sản phẩm)\n\n"
            "<b>5. Gửi Trực Tiếp File Video Từ Điện Thoại:</b>\n"
            "• Đính kèm gửi thẳng 1 file video MP4 từ máy bạn (kèm link Shopee trong phần Caption) ⚡"
        )
        bot.reply_to(message, guide_text)

    @bot.message_handler(commands=["auto"])
    def handle_auto(message):
        """Auto-hunts viral review video & generates personalized Shopee Video from keyword or direct Shopee URL."""
        if not is_authorized(message):
            return

        parts = message.text.split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            bot.reply_to(
                message,
                "💡 <b>Cách dùng lệnh /auto:</b>\n\n"
                "👉 <b>Cách 1 (Chuẩn hoa hồng 100%):</b> Gửi link Shopee kèm tên sản phẩm:\n"
                "<code>/auto &lt;link_shopee&gt; &lt;tên sản phẩm&gt;</code>\n"
                "<i>Ví dụ: <code>/auto https://s.shopee.vn/2VtcqzmZNQ Áo khoác Coolmate</code></i>\n\n"
                "👉 <b>Cách 2 (Tìm nhanh theo từ khóa):</b>\n"
                "<code>/auto &lt;từ khóa sản phẩm&gt;</code>\n"
                "<i>Ví dụ: <code>/auto tai nghe bluetooth không dây</code> hoặc <code>/auto áo croptop</code></i>\n\n"
                "⚡ Bot sẽ tự săn video review hoặc ảnh thật Shopee, viết kịch bản AI và dựng video 9:16 hoàn chỉnh!"
            )
            return

        raw_input = parts[1].strip()

        if pipeline_lock.locked():
            bot.reply_to(
                message,
                "⏳ <b>Hệ thống đang dựng video cho yêu cầu trước!</b>\n"
                "<i>Yêu cầu của bạn đã được đưa vào hàng đợi và sẽ tự động bắt đầu ngay sau khi video hiện tại hoàn tất...</i>"
            )

        with pipeline_lock:
            try:
                fetcher.clean_raw_directories()

                # Check if user provided a direct Shopee URL
                shopee_match = re.search(r'(https?://[^\s]*(?:shopee\.vn|shp\.ee|shope\.ee)[^\s]*)', raw_input)
                if shopee_match:
                    shopee_url = shopee_match.group(1)
                    remaining_text = raw_input.replace(shopee_url, "").strip()
                    custom_title = remaining_text if len(remaining_text) >= 3 else None

                    status_msg = bot.reply_to(
                        message,
                        "🔍 <b>[Tự Động Hóa] Đang bóc tách link Shopee và săn media sản phẩm...</b>"
                    )

                    product = hunter.resolve_shopee_link(shopee_url, custom_title=custom_title, sub_ids=["telegram_bot"])
                    if product.get("status") == "NEED_CUSTOM_TITLE":
                        bot.edit_message_text(product["message"], message.chat.id, status_msg.message_id)
                        return

                    # Clean keyword for review video search
                    prod_title = custom_title or product.get("productName", "")
                    clean_kw = re.sub(r'\[.*?\]|\(.*?\)', '', prod_title).strip()
                    clean_kw = clean_kw.split(" - ")[0].split(" | ")[0][:35]
                else:
                    keyword = raw_input
                    clean_kw = keyword.strip()
                    status_msg = bot.reply_to(
                        message,
                        f"🔍 <b>[Tự Động Hóa] Đang săn video review / ảnh thật Shopee cho:</b> '<code>{clean_kw}</code>'..."
                    )

                    search_link = ShopeeHunter.generate_search_link(clean_kw)
                    product = {
                        "itemId": f"auto_{int(time.time())}",
                        "productName": clean_kw.title(),
                        "price": 0,
                        "sales": 1800,
                        "commissionRate": 0.12,
                        "ratingStar": 4.9,
                        "shortLink": search_link,
                        "highlights": [
                            f"Tiện ích thông minh cho {clean_kw}",
                            "Thiết kế nhỏ gọn, độ bền cao, nhiều lượt đánh giá 5 sao"
                        ]
                    }

                # Hunt single best viral video (max_results=1) or authentic Shopee product photos
                media_info = fetcher.search_viral_videos(clean_kw, max_results=1)

                if media_info.get("type") == "error":
                    logger.warning(f"Video search yielded no clips for '{clean_kw}'. Falling back to authentic product photos...")
                    media_info = fetcher.fetch_media_for_product(product)

                if media_info.get("type") == "video":
                    progress_text = (
                        "🎬 <b>Đã săn được video review viral đúng sản phẩm!</b>\n"
                        "✍️ Đang viết kịch bản AI, tạo Caption & Hashtags và render video chuẩn CapCut Studio..."
                    )
                else:
                    progress_text = (
                        "📸 <b>Đã tải bộ ảnh sản phẩm chính hãng từ Shopee!</b>\n"
                        "✍️ Đang tạo video chuyển cảnh Ken Burns, kịch bản AI & lồng tiếng..."
                    )

                bot.edit_message_text(
                    progress_text,
                    message.chat.id,
                    status_msg.message_id
                )

                _execute_render_pipeline(message, status_msg, product, media_info, user_notes=f"Review chân thật {clean_kw}")
            except Exception as e:
                logger.error(f"Error in /auto: {e}")
                bot.edit_message_text(f"❌ Lỗi tự động hóa: {str(e)}", message.chat.id, status_msg.message_id)

    @bot.message_handler(commands=["hunt"])
    def handle_hunt(message):
        if not is_authorized(message):
            return

        parts = message.text.split(maxsplit=1)
        keyword = parts[1].strip() if len(parts) > 1 else "đồ gia dụng thông minh"

        bot.reply_to(message, f"🔍 <i>Đang quét top sản phẩm hoa hồng cao cho từ khóa: '<b>{keyword}</b>'...</i>")

        try:
            top_products = hunter.hunt_top_products(keyword, limit=5)
            if not top_products:
                bot.reply_to(message, f"⚠️ Không tìm thấy sản phẩm phù hợp cho từ khóa: {keyword}")
                return

            reply_lines = [f"🔥 <b>TOP SẢN PHẨM HOA HỒNG CAO CHO: '{keyword}'</b>\n"]
            for idx, p in enumerate(top_products, start=1):
                name = p.get("productName", "")[:45]
                price = p.get("price", 0)
                comm = float(p.get("commissionRate", 0)) * 100
                sales = p.get("sales", 0)
                item_id = p.get("itemId", "")

                reply_lines.append(
                    f"<b>{idx}. {name}...</b>\n"
                    f"💰 Giá: {price:,} đ | 🎁 Hoa hồng: <b>{comm:.1f}%</b> | Đã bán: {sales:,}\n"
                    f"👉 Bấm để dựng: <code>/make {item_id}</code>\n"
                )

            reply_lines.append("<i>Mẹo: Nhấp vào lệnh /make bên trên để tạo video ngay lập tức!</i>")
            bot.reply_to(message, "\n".join(reply_lines))
        except Exception as e:
            logger.error(f"Error in /hunt: {e}")
            bot.reply_to(message, f"❌ Lỗi khi quét sản phẩm: {str(e)}")

    @bot.message_handler(commands=["make"])
    def handle_make(message):
        if not is_authorized(message):
            return

        parts = message.text.split()
        if len(parts) < 2:
            bot.reply_to(message, "⚠️ Vui lòng cung cấp mã sản phẩm. Cú pháp: <code>/make &lt;item_id&gt;</code>")
            return

        item_id = parts[1].strip()
        if pipeline_lock.locked():
            bot.reply_to(message, "⏳ <i>Hệ thống đang bận render video trước. Lệnh của bạn đã được xếp vào hàng đợi...</i>")

        with pipeline_lock:
            status_msg = bot.reply_to(message, f"⏳ <i>Đã nhận yêu cầu! Đang dựng video cho sản phẩm ID: <code>{item_id}</code>...</i>")

            try:
                # 1. Product Metadata
                product = hunter.get_product_by_id(item_id)
                if not product:
                    # Fallback mock product
                    product = {
                        "itemId": item_id,
                        "productName": f"Sản Phẩm Shopee {item_id}",
                        "price": 149000,
                        "sales": 3200,
                        "ratingStar": 4.9,
                        "commissionRate": 0.12,
                        "productLink": f"https://shopee.vn/product/123/{item_id}",
                        "shortLink": hunter.generate_short_link(f"https://shopee.vn/product/123/{item_id}", sub_ids=["telegram_bot"]),
                        "imageUrls": [
                            "https://images.unsplash.com/photo-1583863788434-e58a36330cf0?w=800",
                            "https://images.unsplash.com/photo-1609081219090-a6d8173087ec?w=800"
                        ],
                        "highlights": ["Chất lượng cao bền bỉ", "Tiện ích cho cuộc sống hàng ngày"]
                    }

                # 2. Media
                media_info = fetcher.fetch_media_for_product(product)
                if media_info.get("type") == "error":
                    bot.edit_message_text(media_info["message"], message.chat.id, status_msg.message_id)
                    return

                # 3. Script
                script = script_gen.generate_script(product)

                # 4. Render
                video_path = builder.build_video(product, script, media_info)

                # 5. Send Video
                caption = notifier.format_caption(product, script_data=script)
                send_video_with_retry(message.chat.id, video_path, caption)

                notifier.record_processed_item(item_id, product)
                bot.edit_message_text("✅ <b>Dựng video thành công! Video đã được gửi đến bạn bên dưới.</b>", message.chat.id, status_msg.message_id)
            except Exception as e:
                logger.error(f"Error in /make {item_id}: {e}")
                bot.reply_to(message, f"❌ Lỗi khi tạo video: {str(e)}")

    user_pending_videos = {}

    def _execute_render_pipeline(message, status_msg, product, media_info, user_notes=None):
        """Unified rendering and delivery pipeline for both URL and uploaded file flows."""
        try:
            # Step 3: Generate Script
            logger.info("Generating high-converting script...")
            script = script_gen.generate_script(product, user_notes=user_notes)

            # Step 4: Render Video
            logger.info("Rendering video...")
            video_path = builder.build_video(product, script, media_info)

            # Step 5: Upload Video to Telegram
            logger.info("Uploading video to Telegram...")
            try:
                bot.edit_message_text(
                    "📤 <b>Đã render xong video 9:16! Đang tải lên Telegram...</b>",
                    message.chat.id,
                    status_msg.message_id
                )
            except Exception:
                pass

            caption = notifier.format_caption(product, script_data=script)
            send_video_with_retry(message.chat.id, video_path, caption)

            notifier.record_processed_item(product.get("itemId", "custom"), product)

            # Clean up temporary raw videos to save disk space
            if media_info.get("type") == "video":
                for v_file in media_info.get("files", []):
                    try:
                        if os.path.exists(v_file):
                            os.remove(v_file)
                    except Exception:
                        pass

            bot.edit_message_text(
                "✅ <b>Hoàn tất 100%! Video chuẩn thuật toán Shopee Video đã sẵn sàng đăng tải.</b>",
                message.chat.id,
                status_msg.message_id
            )

        except Exception as e:
            logger.error(f"Pipeline error processing request: {e}")
            err_str = str(e)
            if "timed out" in err_str.lower() or "timeout" in err_str.lower() or "connection aborted" in err_str.lower():
                err_msg = (
                    "⚠️ <b>Video đã dựng xong thành công nhưng đường truyền gửi lên Telegram bị nghẽn (Timeout)!</b>\n\n"
                    "📁 <i>File video hoàn thiện đã được lưu an toàn tại thư mục <code>output/</code> trên máy tính của bạn.</i>\n"
                    "💡 <i>Bạn hãy khởi động lại bot hoặc kiểm tra lại đường truyền mạng nhé.</i>"
                )
            else:
                err_msg = f"❌ <b>Đã xảy ra lỗi trong quá trình xử lý:</b>\n<code>{err_str}</code>"
            bot.edit_message_text(
                err_msg,
                message.chat.id,
                status_msg.message_id
            )

    def handle_csv_batch(message):
        """Processes bulk products from Shopee Affiliate Portal CSV file."""
        status_msg = bot.reply_to(message, "📂 <b>Đang đọc file CSV từ Shopee Affiliate Portal...</b>")
        try:
            file_info = bot.get_file(message.document.file_id)
            csv_bytes = bot.download_file(file_info.file_path)

            try:
                csv_text = csv_bytes.decode("utf-8-sig")
            except Exception:
                csv_text = csv_bytes.decode("utf-8", errors="ignore")

            reader = csv.DictReader(io.StringIO(csv_text))
            rows = list(reader)

            if not rows:
                bot.edit_message_text("⚠️ File CSV trống hoặc không đúng định dạng.", message.chat.id, status_msg.message_id)
                return

            # Identify columns
            name_col = None
            link_col = None
            comm_col = None
            price_col = None
            sales_col = None
            image_col = None

            first_row = rows[0]
            for col in first_row.keys():
                col_lower = str(col).lower().strip()
                if any(k in col_lower for k in ["item name", "tên ưu đãi", "tên sản phẩm", "product name", "tên hàng", "tên", "tiêu đề", "title"]):
                    if not name_col:
                        name_col = col
                if any(k in col_lower for k in ["tracking link ngắn", "tracking link", "link rút gọn", "short link", "shortlink"]):
                    link_col = col
                elif not link_col and any(k in col_lower for k in ["link tiếp thị", "affiliate link", "offer link", "link liên kết", "link sản phẩm", "link ưu đãi", "url", "link"]):
                    link_col = col
                if any(k in col_lower for k in ["commission rate", "hoa hồng", "tỷ lệ hoa hồng", "commission", "rate"]):
                    if not comm_col:
                        comm_col = col
                if any(k in col_lower for k in ["price", "giá bán", "giá", "original price", "giá gốc"]):
                    if not price_col:
                        price_col = col
                if any(k in col_lower for k in ["sales", "đã bán", "lượt bán", "historical sold", "sold"]):
                    if not sales_col:
                        sales_col = col
                if any(k in col_lower for k in ["image", "hình ảnh", "image url", "photo", "link ảnh", "ảnh"]):
                    if not image_col:
                        image_col = col

            if not name_col:
                cols = list(first_row.keys())
                name_col = cols[0]
            if not link_col:
                cols = list(first_row.keys())
                link_col = cols[1] if len(cols) > 1 else cols[0]

            products = []
            for r in rows:
                p_name = (r.get(name_col) or "").strip()
                p_link = (r.get(link_col) or "").strip()
                if not p_name:
                    continue
                
                comm_val = 0.08
                if comm_col and r.get(comm_col):
                    try:
                        clean_comm_str = str(r[comm_col]).replace(",", ".").strip()
                        clean_num = re.sub(r'[^\d.]', '', clean_comm_str)
                        if clean_num:
                            comm_val = float(clean_num)
                            if comm_val > 1.0:
                                comm_val = comm_val / 100.0
                    except Exception:
                        pass

                price_val = 0
                if price_col and r.get(price_col):
                    try:
                        clean_p = re.sub(r'[^\d]', '', str(r[price_col]))
                        if clean_p:
                            price_val = int(clean_p)
                    except Exception:
                        pass

                sales_val = 1200
                if sales_col and r.get(sales_col):
                    try:
                        clean_s = re.sub(r'[^\d]', '', str(r[sales_col]))
                        if clean_s:
                            sales_val = int(clean_s)
                    except Exception:
                        pass

                image_urls = []
                if image_col and r.get(image_col):
                    img_u = str(r[image_col]).strip()
                    if img_u.startswith("http"):
                        image_urls.append(img_u)

                products.append({
                    "itemId": f"csv_{abs(hash(p_name)) % 100000000}",
                    "productName": p_name,
                    "shortLink": p_link if p_link.startswith("http") else ShopeeHunter.generate_search_link(p_name),
                    "commissionRate": comm_val,
                    "price": price_val,
                    "sales": sales_val,
                    "ratingStar": 4.9,
                    "imageUrls": image_urls,
                    "highlights": [f"Sản phẩm chọn lọc từ danh sách Affiliate: {p_name[:40]}"]
                })

            if not products:
                bot.edit_message_text("⚠️ Không tìm thấy sản phẩm hợp lệ trong file CSV.", message.chat.id, status_msg.message_id)
                return

            # Sort by commission descending to get Top 3
            products.sort(key=lambda x: x["commissionRate"], reverse=True)
            top_products = products[:3]

            bot.edit_message_text(
                f"📊 <b>Đã nhận diện {len(products)} sản phẩm trong file CSV!</b>\n\n"
                f"🚀 <b>Bắt đầu tự động dựng video cho Top {len(top_products)} sản phẩm tiềm năng nhất:</b>\n" +
                "\n".join([f"• <b>{p['productName'][:35]}...</b> (Hoa hồng: {p['commissionRate']*100:.1f}%)" for p in top_products]),
                message.chat.id,
                status_msg.message_id
            )

            with pipeline_lock:
                for idx, prod in enumerate(top_products):
                    item_status = bot.reply_to(
                        message,
                        f"⏳ <b>[{idx+1}/{len(top_products)}] Đang tự động săn video review & dựng video:</b>\n"
                        f"👉 <b>{prod['productName']}</b>"
                    )
                    try:
                        fetcher.clean_raw_directories()
                        clean_search_kw = extract_clean_search_keyword(prod['productName'], gemini_client=script_gen.client)
                        logger.info(f"CSV Item '{prod['productName']}' mapped to clean search keyword: '{clean_search_kw}'")

                        # Priority 1: Search real review video (YouTube Shorts / TikTok)
                        media_info = fetcher.search_viral_videos(clean_search_kw, max_results=1)
                        if media_info.get("type") == "error":
                            if prod.get("imageUrls"):
                                media_info = fetcher.fetch_media_for_product(prod)
                            else:
                                real_imgs = fetcher.search_and_download_product_images(clean_search_kw, item_id="csv_fallback", max_count=5)
                                if real_imgs:
                                    media_info = {"type": "images", "files": real_imgs, "source": "product_photos_fallback"}

                        _execute_render_pipeline(message, item_status, prod, media_info, user_notes=f"Sản phẩm: {clean_search_kw}")
                        time.sleep(2)
                    except Exception as item_err:
                        logger.error(f"Error processing CSV item {prod['productName']}: {item_err}")
                        bot.edit_message_text(f"❌ Lỗi xử lý sản phẩm {idx+1}: {item_err}", message.chat.id, item_status.message_id)

            bot.reply_to(message, "🎉 <b>Đã hoàn thành toàn bộ danh sách dựng video từ file CSV của bạn!</b>")

        except Exception as e:
            logger.error(f"Error processing CSV file: {e}")
            bot.edit_message_text(f"❌ Lỗi khi đọc file CSV: {str(e)}", message.chat.id, status_msg.message_id)

    @bot.message_handler(content_types=['video', 'document'])
    def handle_direct_video_file(message):
        """Handles video files attached directly in Telegram from phone or computer, or bulk CSV files."""
        if not is_authorized(message):
            return

        if message.document and (message.document.file_name or "").lower().endswith(".csv"):
            handle_csv_batch(message)
            return

        file_id = None
        if message.video:
            file_id = message.video.file_id
        elif message.document:
            mime = (message.document.mime_type or "").lower()
            fname = (message.document.file_name or "").lower()
            if "video" in mime or fname.endswith(('.mp4', '.mov', '.mkv', '.webm')):
                file_id = message.document.file_id

        if not file_id:
            bot.reply_to(message, "⚠️ File đính kèm không phải là định dạng video hợp lệ (MP4/MOV).")
            return

        status_msg = bot.reply_to(message, "⏳ <i>Đang nhận file video trực tiếp từ Telegram...</i>")

        try:
            file_info = bot.get_file(file_id)
            downloaded_bytes = bot.download_file(file_info.file_path)

            fetcher.clean_raw_directories()
            saved_video_path = os.path.join(fetcher.raw_videos_dir, "telegram_upload.mp4")
            with open(saved_video_path, "wb") as f:
                f.write(downloaded_bytes)

            logger.info(f"Saved direct video upload from chat {message.chat.id}: {saved_video_path} ({len(downloaded_bytes)} bytes)")

            # Check if caption contains Shopee link
            caption_text = message.caption or ""
            shopee_match = re.search(r'(https?://[^\s]*(?:shopee\.vn|shp\.ee|shope\.ee)[^\s]*)', caption_text)

            if shopee_match:
                shopee_url = shopee_match.group(1)
                cleaned_caption = caption_text.replace(shopee_url, "").strip()
                custom_title = cleaned_caption if len(cleaned_caption) >= 3 else None

                bot.edit_message_text(
                    "⏳ <b>Đã nhận file video và link Shopee! Đang viết kịch bản AI và dựng video 9:16...</b>",
                    message.chat.id,
                    status_msg.message_id
                )

                product = hunter.resolve_shopee_link(shopee_url, custom_title=custom_title, sub_ids=["telegram_bot"])
                if product.get("status") == "NEED_CUSTOM_TITLE":
                    user_pending_videos[str(message.chat.id)] = {
                        "video_file": saved_video_path,
                        "shopee_url": shopee_url,
                        "timestamp": time.time()
                    }
                    bot.edit_message_text(
                        "⚠️ <b>Shopee đang chặn quét tự động link này.</b>\n\n"
                        "Bạn hãy nhắn lại <b>tên sản phẩm</b> để Bot tiến hành dựng video ngay nhé!",
                        message.chat.id,
                        status_msg.message_id
                    )
                    return

                media_info = {"type": "video", "files": [saved_video_path]}
                _execute_render_pipeline(message, status_msg, product, media_info, user_notes=custom_title)
            else:
                user_pending_videos[str(message.chat.id)] = {
                    "video_file": saved_video_path,
                    "timestamp": time.time()
                }
                bot.edit_message_text(
                    "📥 <b>Đã nhận file video của bạn thành công!</b>\n\n"
                    "👉 Bây giờ bạn hãy gửi thêm <b>link Shopee</b> của sản phẩm (kèm tên sản phẩm) để Bot tiến hành dựng video ngay nhé!",
                    message.chat.id,
                    status_msg.message_id
                )
        except Exception as e:
            logger.error(f"Error handling direct video upload: {e}")
            bot.edit_message_text(f"❌ Lỗi khi nhận file video: {str(e)}", message.chat.id, status_msg.message_id)

    @bot.message_handler(func=lambda m: True)
    def handle_direct_links(message):
        """Auto-detects Shopee and Douyin/TikTok links sent in plain text, or pairs with pending uploaded video."""
        if not is_authorized(message):
            return

        text = message.text or ""
        lines = [line.strip() for line in text.split("\n") if line.strip()]

        # Find URLs
        shopee_urls: List[str] = []
        video_urls: List[str] = []
        notes_lines: List[str] = []

        for line in lines:
            if re.search(r'https?://[^\s]*(?:shopee\.vn|shp\.ee|shope\.ee)', line):
                m = re.search(r'(https?://[^\s]+)', line)
                if m:
                    shopee_urls.append(m.group(1))
            elif re.search(r'https?://[^\s]*(?:douyin\.com|tiktok\.com)', line):
                m = re.search(r'(https?://[^\s]+)', line)
                if m:
                    video_urls.append(m.group(1))
            else:
                if not line.startswith("/"):
                    notes_lines.append(line)

        # Check for pending uploaded video from this user
        pending_video = user_pending_videos.pop(str(message.chat.id), None)
        direct_video_file = None
        if pending_video and (time.time() - pending_video.get("timestamp", 0) < 180):
            if os.path.exists(pending_video["video_file"]):
                direct_video_file = pending_video["video_file"]
                if not shopee_urls and pending_video.get("shopee_url"):
                    shopee_urls = [pending_video["shopee_url"]]
                logger.info(f"Paired text message with pending uploaded video: {direct_video_file}")

        if not shopee_urls:
            bot.reply_to(
                message,
                "💡 <i>Gợi ý: Hãy gửi kèm ít nhất 1 link sản phẩm Shopee (hoặc dùng <code>/hunt &lt;từ khóa&gt;</code> để tìm).</i>"
            )
            return

        shopee_url = shopee_urls[0]
        user_notes = " ".join(notes_lines).strip() if notes_lines else None

        if pipeline_lock.locked():
            bot.reply_to(message, "⏳ <i>Hệ thống đang render video cho yêu cầu trước. Yêu cầu của bạn đã vào hàng đợi...</i>")

        with pipeline_lock:
            status_msg = bot.reply_to(
                message,
                "⏳ <b>Đã nhận yêu cầu! Đang chuẩn bị video, viết kịch bản và render video 9:16...</b>"
            )

            try:
                # Step 1: Resolve Shopee Link & ShortLink (prioritizing custom title if provided)
                logger.info(f"Resolving Shopee Link: {shopee_url} (custom title: '{user_notes}')")
                product = hunter.resolve_shopee_link(shopee_url, custom_title=user_notes, sub_ids=["telegram_bot"])

                # If Shopee blocked title extraction and user didn't enter custom title:
                if product.get("status") == "NEED_CUSTOM_TITLE":
                    if direct_video_file:
                        user_pending_videos[str(message.chat.id)] = {
                            "video_file": direct_video_file,
                            "shopee_url": shopee_url,
                            "timestamp": time.time()
                        }
                    bot.edit_message_text(product["message"], message.chat.id, status_msg.message_id)
                    return

                # Step 2: Fetch Media
                if direct_video_file and os.path.exists(direct_video_file):
                    logger.info(f"Using direct video file: {direct_video_file}")
                    media_info = {"type": "video", "files": [direct_video_file]}
                else:
                    logger.info(f"Fetching media (found {len(video_urls)} video URLs)...")
                    media_info = fetcher.fetch_media_for_product(product, direct_video_urls=video_urls)

                # If user requested video reviews but all downloads failed:
                if media_info.get("type") == "error":
                    bot.edit_message_text(media_info["message"], message.chat.id, status_msg.message_id)
                    return

                # Step 3, 4, 5: Execute pipeline
                _execute_render_pipeline(message, status_msg, product, media_info, user_notes=user_notes)

            except Exception as e:
                logger.error(f"Pipeline error processing link: {e}")
                bot.edit_message_text(
                    f"❌ <b>Đã xảy ra lỗi trong quá trình xử lý:</b>\n<code>{str(e)}</code>",
                    message.chat.id,
                    status_msg.message_id
                )

    def process_pending_updates() -> int:
        """
        Fetches all pending messages from authorized chat ID using bot.get_updates(timeout=10),
        processes each update sequentially (downloads, generates scripts, renders video, delivers back),
        acknowledges offset with Telegram (offset=last_id + 1), and exits.
        Designed for GitHub Actions and serverless cron execution.
        """
        logger.info("==================================================================")
        logger.info("⚡ BOT-ONCE MODE: Checking for pending Telegram updates...")
        logger.info(f"   Authorized Chat ID: {authorized_chat_id or 'ALL (Open)'}")
        logger.info("==================================================================")

        try:
            updates = bot.get_updates(timeout=timeout, allowed_updates=["message"])
            if not updates:
                logger.info("No pending Telegram updates found in queue. Exiting cleanly.")
                return 0

            # Filter updates belonging to authorized chat (or all if not restricted)
            target_updates = []
            for u in updates:
                if u.message:
                    sender_id = str(u.message.chat.id).strip()
                    if not authorized_chat_id or sender_id == authorized_chat_id:
                        target_updates.append(u)
                    else:
                        logger.warning(f"Skipping unauthorized message from Chat ID: {sender_id}")

            logger.info(f"Retrieved {len(updates)} update(s) ({len(target_updates)} authorized). Processing sequentially...")

            for upd in target_updates:
                try:
                    logger.info(f"Processing update {upd.update_id} from chat {upd.message.chat.id}...")
                    bot.process_new_updates([upd])
                except Exception as proc_err:
                    logger.error(f"Error processing update {upd.update_id}: {proc_err}")

            # Acknowledge all retrieved updates with Telegram so they are marked as handled
            last_id = max(u.update_id for u in updates)
            bot.get_updates(offset=last_id + 1, limit=1, timeout=1)
            logger.info(f"Successfully processed queue and marked offset up to {last_id + 1}. Exiting cleanly.")
            return len(target_updates)
        except Exception as e:
            logger.error(f"Error executing bot-once update check: {e}")
            raise e

    def process_session_updates(duration_mins: int) -> int:
        """
        Polls for pending and incoming Telegram messages in real time for duration_mins.
        Provides instant 2-second responses during the GitHub Actions job run.
        """
        logger.info("==================================================================")
        logger.info(f"⚡ BOT-SESSION MODE: Listening in real-time for {duration_mins} minute(s)...")
        logger.info(f"   Authorized Chat ID: {authorized_chat_id or 'ALL (Open)'}")
        logger.info("==================================================================")

        end_time = time.time() + (duration_mins * 60)
        total_processed = 0
        current_offset = None

        while time.time() < end_time:
            remaining = int(end_time - time.time())
            try:
                poll_timeout = min(10, max(2, remaining))
                kwargs = {"timeout": poll_timeout, "allowed_updates": ["message"]}
                if current_offset is not None:
                    kwargs["offset"] = current_offset

                updates = bot.get_updates(**kwargs)
                if not updates:
                    time.sleep(1)
                    continue

                target_updates = []
                for u in updates:
                    if u.message:
                        sender_id = str(u.message.chat.id).strip()
                        if not authorized_chat_id or sender_id == authorized_chat_id:
                            target_updates.append(u)
                        else:
                            logger.warning(f"Skipping unauthorized message from Chat ID: {sender_id}")

                if target_updates:
                    logger.info(f"Retrieved {len(updates)} update(s) ({len(target_updates)} authorized). Processing sequentially...")
                    for upd in target_updates:
                        try:
                            logger.info(f"Processing update {upd.update_id} from chat {upd.message.chat.id}...")
                            bot.process_new_updates([upd])
                            total_processed += 1
                        except Exception as proc_err:
                            logger.error(f"Error processing session update {upd.update_id}: {proc_err}")

                # Acknowledge offset with Telegram
                last_id = max(u.update_id for u in updates)
                current_offset = last_id + 1
                bot.get_updates(offset=current_offset, limit=1, timeout=1)

            except Exception as poll_err:
                logger.warning(f"Session polling exception: {poll_err}. Retrying in 3s...")
                time.sleep(3)

        logger.info(f"Session completed cleanly after {duration_mins} minutes. Total processed: {total_processed}. Exiting.")
        return total_processed

    if once:
        return process_pending_updates()

    if session_minutes > 0:
        return process_session_updates(session_minutes)

    logger.info("==================================================================")
    logger.info("🤖 TELEGRAM BOT LISTENER IS ACTIVE & POLLING FOR COMMANDS...")
    logger.info(f"   Authorized Chat ID: {authorized_chat_id or 'ALL (Open)'}")
    logger.info("==================================================================")

    # Cloud Deployment Helper: Start dummy HTTP health check if PORT is specified (e.g., Render.com Web Service)
    port_env = os.getenv("PORT")
    if port_env:
        try:
            class HealthHandler(BaseHTTPRequestHandler):
                def do_GET(self):
                    self.send_response(200)
                    self.send_header("Content-type", "text/plain; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(b"Shopee Affiliate Automation Bot is healthy and polling 24/7 OK!\n")

                def log_message(self, format, *args):
                    pass

            p_val = int(port_env)
            server = HTTPServer(("0.0.0.0", p_val), HealthHandler)
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            logger.info(f"🌐 Cloud Health Server listening on 0.0.0.0:{p_val} (Render.com compatibility)")
        except Exception as he:
            logger.warning(f"Could not initialize Cloud Health Server: {he}")

    # Infinite resilient polling loop
    while True:
        try:
            bot.infinity_polling(timeout=20, long_polling_timeout=20)
        except Exception as err:
            logger.warning(f"Telegram polling exception: {err}. Reconnecting in 5s...")
            time.sleep(5)

def process_pending_updates(timeout: int = 10) -> int:
    """Top-level convenience function for bot-once invocation."""
    return start_bot_listener(once=True, timeout=timeout)

if __name__ == "__main__":
    start_bot_listener()
