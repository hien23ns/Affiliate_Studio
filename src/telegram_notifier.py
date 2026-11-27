import os
import json
import logging
from typing import Dict, Any, Optional
import requests
from dotenv import load_dotenv

logger = logging.getLogger("TelegramNotifier")

class TelegramNotifier:
    """
    Module 5: Telegram Distribution & Notification Service.
    - Formats conversion-optimized captions with personalized viral hook and SEO hashtags.
    - Includes 1-tap copy block for direct pasting into Shopee Video description.
    - Uploads rendered MP4 video via Telegram Bot API (/sendVideo).
    - Safely logs output to terminal if TELEGRAM_BOT_TOKEN is missing or mock.
    - Manages processed_items.json deduplication registry.
    """
    def __init__(
        self,
        bot_token: Optional[str] = None,
        chat_id: Optional[str] = None,
        history_file: str = "processed_items.json"
    ):
        load_dotenv()
        self.bot_token = bot_token or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        self.chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID", "").strip()
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.history_path = os.path.join(base_dir, history_file)

    def format_caption(self, product: Dict[str, Any], script_data: Optional[Dict[str, Any]] = None) -> str:
        """Constructs Telegram caption with personalized viral hook, specs, and 1-tap copy block."""
        name = product.get("productName", "Sản phẩm Shopee")
        price = product.get("price", 0)
        formatted_price = f"{price:,} đ" if price else "Giá cực ưu đãi"
        commission = float(product.get("commissionRate", 0.0)) * 100
        short_link = product.get("shortLink", "https://shopee.vn")
        sales = product.get("sales", 0)
        rating = product.get("ratingStar", 5.0)

        # Extract personalized viral caption and hashtags
        viral_caption = ""
        hashtags = []
        if isinstance(script_data, dict):
            viral_caption = script_data.get("viral_caption", "").strip()
            hashtags = script_data.get("hashtags", [])

        if not viral_caption:
            viral_caption = f"Món đồ chân ái này săn được giá siêu hời, xem ngay kẻo hết deal nha! 👇"

        if not hashtags:
            hashtags = ["#ShopeeVideo", "#ShopeeAffiliate", "#SanSaleShopee", "#GiaDungThongMinh", "#ReviewChanThat"]

        hashtags_str = " ".join(hashtags)

        if "shopee.vn/search" in short_link:
            link_line = (
                f"🔗 <b>Link Tìm Kiếm Deal:</b> {short_link}\n"
                f"💡 <i>Mẹo: Khi đăng video, bấm [Thêm Sản Phẩm] chọn shop có nhãn [Hoa Hồng Xtra] để nhận hoa hồng!</i>"
            )
        else:
            link_line = f"🔗 <b>Link Mua Hàng:</b> {short_link}"

        caption = (
            f"🎬 <b>SHOPEE VIDEO SẴN SÀNG ĐĂNG TẢI</b>\n\n"
            f"📦 <b>Sản phẩm:</b> {name}\n"
            f"💰 <b>Giá bán:</b> {formatted_price}\n"
            f"⭐ <b>Đánh giá:</b> {rating} / 5.0 ({sales:,} lượt mua)\n"
            f"🎁 <b>Hoa hồng ước tính:</b> {commission:.1f}%\n"
            f"{link_line}\n\n"
            f"📝 <b>Caption Viral & Hashtags:</b>\n"
            f"<i>{viral_caption}</i>\n\n"
            f"{hashtags_str}\n\n"
            f"📋 <b>CHẠM ĐỂ COPY ĐĂNG SHOPEE VIDEO:</b>\n"
            f"<code>{viral_caption}\n\n{hashtags_str}</code>"
        )
        return caption

    def record_processed_item(self, item_id: str, product_meta: Optional[Dict[str, Any]] = None):
        """Appends item_id to processed_items.json to prevent duplicate production."""
        item_id = str(item_id)
        data: Dict[str, Any] = {}

        if os.path.exists(self.history_path):
            try:
                with open(self.history_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                    if isinstance(raw, list):
                        data = {str(k): {} for k in raw}
                    elif isinstance(raw, dict):
                        data = raw
            except Exception as e:
                logger.warning(f"Could not parse {self.history_path}: {e}")

        data[item_id] = {
            "name": product_meta.get("productName") if product_meta else "",
            "shortLink": product_meta.get("shortLink") if product_meta else "",
            "processed_at": str(os.getenv("GITHUB_RUN_ID", "local_run"))
        }

        try:
            with open(self.history_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            logger.info(f"Recorded itemId={item_id} into {self.history_path}")
        except Exception as e:
            logger.error(f"Failed to save processed history: {e}")

    def send_video(self, video_path: str, product: Dict[str, Any], script_data: Optional[Dict[str, Any]] = None) -> bool:
        """
        Sends video to Telegram chat.
        Gracefully falls back to terminal print if token is missing.
        """
        caption = self.format_caption(product, script_data=script_data)
        item_id = str(product.get("itemId", ""))

        if not self.bot_token or not self.chat_id or self.bot_token.lower() == "mock":
            logger.info("================ TELEGRAM NOTIFIER (OFFLINE/MOCK) ================")
            logger.info(f"Video File: {video_path}")
            logger.info(f"Caption:\n{caption}")
            logger.info("==================================================================")
            # Record item history even in mock mode
            if item_id:
                self.record_processed_item(item_id, product)
            return True

        url = f"https://api.telegram.org/bot{self.bot_token}/sendVideo"
        logger.info(f"Uploading video to Telegram (Chat ID: {self.chat_id})...")

        try:
            with open(video_path, "rb") as vf:
                files = {"video": vf}
                data = {
                    "chat_id": self.chat_id,
                    "caption": caption,
                    "parse_mode": "HTML",
                    "supports_streaming": True
                }
                resp = requests.post(url, data=data, files=files, timeout=(60, 300))

            if resp.status_code == 200:
                logger.info("Successfully delivered video to Telegram!")
                if item_id:
                    self.record_processed_item(item_id, product)
                return True
            else:
                logger.error(f"Telegram API Error HTTP {resp.status_code}: {resp.text}")
                return False
        except Exception as e:
            logger.error(f"Failed to send video to Telegram: {e}")
            return False

if __name__ == "__main__":
    notifier = TelegramNotifier()
    demo_prod = {
        "itemId": "demo_123",
        "productName": "Quạt Mini Cầm Tay Tích Điện",
        "price": 89000,
        "commissionRate": 0.12,
        "ratingStar": 4.9,
        "sales": 1500,
        "shortLink": "https://s.shopee.vn/mock_123"
    }
    demo_script = {
        "viral_caption": "Trời nóng thế này mà không có em quạt gấp gọn này thì chịu sao nổi! 👇",
        "hashtags": ["#QuatMini", "#QuatCamTay", "#GiaiNhietMuaHe", "#DoGiaDung", "#ShopeeVideo", "#ReviewChanThat"]
    }
    print(notifier.format_caption(demo_prod, script_data=demo_script))
