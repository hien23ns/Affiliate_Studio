import os
import re
import json
import logging
from typing import Dict, List, Any, Optional
from dotenv import load_dotenv

logger = logging.getLogger("ScriptGenerator")

class ScriptResult(dict):
    """
    Subclass of dict to hold voice_script, viral_caption, and hashtags,
    while returning voice_script when evaluated as a string (str(res)),
    ensuring 100% backward compatibility with all legacy code.
    """
    def __init__(self, voice_script: str, viral_caption: str, hashtags: List[str]):
        super().__init__({
            "voice_script": voice_script,
            "viral_caption": viral_caption,
            "hashtags": hashtags,
            "script": voice_script
        })

    def __str__(self) -> str:
        return self.get("voice_script", "")

def sanitize_for_tts(text: str) -> str:
    """
    Sanitizes script text for speech synthesis (Edge-TTS / gTTS):
    - Expands symbols: %, &, +, /
    - Formats technical abbreviations:
        Type-C / Type C -> Tai-xi
        Lightning -> Lai-ning
        Bluetooth -> Bờ-lu-tút
        Review -> rì-viu
        USB -> U-ét-bi
        LED -> Lét
        65W -> 65 Oát
        12000Pa -> 12000 Pa-xcan
    - Normalizes currency: 129k -> 129 nghìn đồng, 129000 đ -> 129000 đồng
    - Replaces words that trigger Azure TTS phoneme exceptions in Vietnamese
    - Normalizes punctuation and spacing.
    """
    t = text

    # Common brand & foreign words phonetically adapted for Vietnamese Edge-TTS
    t = re.sub(r'\bcoolmate\b', 'Cun mét', t, flags=re.IGNORECASE)
    t = re.sub(r'\bdaily\s*wear\b', 'Đây li goe', t, flags=re.IGNORECASE)
    t = re.sub(r'\buv\b', 'U Vê', t, flags=re.IGNORECASE)
    t = re.sub(r'\btype[-\s]?c\b', 'Tai xi', t, flags=re.IGNORECASE)
    t = re.sub(r'\blightning\b', 'Lai ning', t, flags=re.IGNORECASE)
    t = re.sub(r'\bbluetooth\b', 'Bờ lu tút', t, flags=re.IGNORECASE)
    t = re.sub(r'\breview\b', 'rì viu', t, flags=re.IGNORECASE)
    t = re.sub(r'\bmicro[-\s]?usb\b', 'Mai cờ rô U ét bi', t, flags=re.IGNORECASE)
    t = re.sub(r'\busb\b', 'U ét bi', t, flags=re.IGNORECASE)
    t = re.sub(r'\bled\b', 'Lét', t, flags=re.IGNORECASE)

    # Power & Pressure Units
    t = re.sub(r'(\d+)\s*w\b', r'\1 Oát', t, flags=re.IGNORECASE)
    t = re.sub(r'(\d+)\s*pa\b', r'\1 Pa xcan', t, flags=re.IGNORECASE)

    # Currencies & Numbers
    t = re.sub(r'(\d+)\s*k\b', r'\1 nghìn đồng', t, flags=re.IGNORECASE)
    t = re.sub(r'(\d+),(\d+)', r'\1\2', t)
    t = re.sub(r'(\d+)\s*(?:đ|vnd|vnđ)\b', r'\1 đồng', t, flags=re.IGNORECASE)

    # Math & Symbols
    t = t.replace("%", " phần trăm ")
    t = t.replace("&", " và ")
    t = t.replace("+", " cộng ")
    t = t.replace("/", " trên ")

    # Phrasal adjustments for smoother Azure voice synthesis
    t = t.replace("cực hời", "rất hời").replace("Cực hời", "Rất hời")
    t = t.replace("cực nhanh", "tốc độ cao").replace("Cực nhanh", "Tốc độ cao")
    t = t.replace("siêu nhanh", "tốc độ cao").replace("Siêu nhanh", "Tốc độ cao")

    # Clean orphaned exclamation words or awkward trailing tokens
    t = re.sub(r'\s+nhé[!.]?$', ' ngay nha!', t, flags=re.IGNORECASE)
    t = re.sub(r'\s+luôn[!.]?$', ' liền nha!', t, flags=re.IGNORECASE)

    # Clean hyphens and extra whitespace
    t = t.replace("-", " ")
    return " ".join(t.split())

class ScriptGenerator:
    """
    Module 3: High-Converting Sales Script & Viral Copy Generator.
    - Uses Google GenAI (gemini-3.5-flash-lite / gemini-3.5-flash) to generate:
      1. voice_script: 20-25s voiceover (55-70 words)
      2. viral_caption: Catchy title/short description (<120 chars) personalized to product benefits
      3. hashtags: 6 non-duplicate hashtags (2 product + 2 benefit + 2 trending)
    - Golden Duration: 20 - 25 seconds (55 - 70 words).
    - Dynamic KOC fallback templates when offline.
    """
    def __init__(self, api_key: Optional[str] = None):
        load_dotenv()
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "").strip()
        self.client = None

        if self.api_key:
            try:
                from google import genai
                self.client = genai.Client(api_key=self.api_key)
                logger.info("ScriptGenerator initialized with Google GenAI SDK.")
            except Exception as e:
                logger.warning(f"Could not initialize Google GenAI Client: {e}. Will use fallback scripts.")
        else:
            logger.info("No GEMINI_API_KEY found. Operating in Dynamic Fallback Script Mode.")

    def _build_prompt(self, product: Dict[str, Any], user_notes: Optional[str] = None) -> str:
        name = product.get("productName", "")
        price = product.get("price", 0)
        sales = product.get("sales", 0)
        highlights = product.get("highlights", [])
        highlights_str = "\n".join([f"- {h}" for h in highlights]) if highlights else "- Chất lượng cao, tiện ích vượt trội"
        notes_str = f"\nGhi chú thêm từ người dùng: {user_notes}\n" if user_notes else ""

        price_text = f"{price:,} đ" if (price and price > 1000) else "Đang có trợ giá ưu đãi cực hời hôm nay"

        return f"""
Bạn là một KOC sáng tạo video triệu view trên Shopee Video và TikTok tại Việt Nam.
Hãy sáng tạo nội dung bán hàng hoàn chỉnh cho sản phẩm sau:

- Tên sản phẩm: {name}
- Giá bán ưu đãi: {price_text}
- Lượt bán chứng thực: {sales:,} người đã mua
- Điểm nổi bật:
{highlights_str}
{notes_str}

BẮT BUỘC TRẢ VỀ DUY NHẤT MỘT ĐỐI TƯỢNG JSON HỢP LỆ GỒM ĐÚNG 3 TRƯỜNG SAU (không kèm chữ nào khác ngoài JSON):
1. "voice_script": Kịch bản lồng tiếng tiếng Việt cực kỳ tự nhiên, mượt mà, chân thực như bạn thân mách nước:
   - Độ dài: Đúng 55 đến 70 từ tiếng Việt (thời lượng đọc chuẩn 20 đến 25 giây).
   - Gồm đúng 4 đến 5 câu ngắn, dứt khoát:
     + Câu 1 (Hook 3s): Mở đầu giật tò mò trực diện (Ví dụ: "Mấy ông xem này, đúng là chân ái luôn đấy!", "Ai đang định mua món này thì dừng lại ba giây nhé!").
     + Câu 2 & 3: Nêu 2 trải nghiệm thực tế đáng tiền nhất, giải quyết nỗi đau người dùng.
     + Câu 4: Nhấn mạnh giá hời và uy tín lượt mua. TUYỆT ĐỐI KHÔNG BAO GIỜ NÓI "0 đồng" hay "chỉ 0 đồng".
     + Câu 5: "Bấm ngay vào giỏ hàng góc trái bên dưới để săn ưu đãi trợ giá Shopee Video nha!"
   - Giọng điệu hào hứng, gần gũi. Tuyệt đối không dùng văn mẫu sáo rỗng.
2. "viral_caption": Tiêu đề hoặc mô tả ngắn (DƯỚI 120 KÝ TỰ) giật tít tự nhiên, kích thích bình luận hoặc bấm vào giỏ hàng, sát thực tế với công dụng cụ thể của đúng sản phẩm này (tuyệt đối không dùng câu chung chung sáo rỗng).
3. "hashtags": Mảng gồm đúng 6 hashtag không trùng lặp:
   - 2 hashtag tên/ngách sản phẩm cụ thể (ví dụ: #TenSanPham, #NganhHang).
   - 2 hashtag công dụng/nỗi đau khách hàng (ví dụ: #GiaiPhapThongMinh, #TienLoiMoiLuc).
   - 2 hashtag xu hướng: "#ShopeeVideo" và "#ReviewChanThat".
"""

    def generate_script_with_ai(self, product: Dict[str, Any], user_notes: Optional[str] = None) -> Optional[ScriptResult]:
        """Calls Gemini API to generate custom script, caption, and hashtags as JSON."""
        if not self.client:
            return None

        prompt = self._build_prompt(product, user_notes=user_notes)
        models_to_try = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-2.5-flash"]
        for model_name in models_to_try:
            try:
                logger.info(f"Generating personalized sales package via {model_name}...")
                response = self.client.models.generate_content(
                    model=model_name,
                    contents=prompt
                )
                raw_text = response.text.strip()
                
                # Extract JSON if enclosed in markdown code fences
                json_match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', raw_text, re.DOTALL)
                if json_match:
                    parsed = json.loads(json_match.group(1))
                else:
                    parsed = json.loads(raw_text)

                voice_raw = parsed.get("voice_script", "").strip()
                caption_raw = parsed.get("viral_caption", "").strip()
                hashtags_raw = parsed.get("hashtags", [])

                if not voice_raw:
                    continue

                cleaned_voice = re.sub(r"\[.*?\]|\(.*?\)", "", voice_raw).strip()
                sanitized_voice = sanitize_for_tts(cleaned_voice)

                # Ensure caption is within 120 chars
                if len(caption_raw) > 120:
                    caption_raw = caption_raw[:117] + "..."

                # Ensure hashtags are valid list of 6 tags
                if not isinstance(hashtags_raw, list) or len(hashtags_raw) < 4:
                    hashtags_raw = self._generate_fallback_hashtags(product)
                
                # Format tags with '#' prefix
                clean_tags = []
                for tag in hashtags_raw[:6]:
                    tag_str = str(tag).strip()
                    if not tag_str.startswith("#"):
                        tag_str = f"#{tag_str}"
                    # Remove invalid characters
                    tag_str = re.sub(r'[^\w#]', '', tag_str)
                    if tag_str and tag_str not in clean_tags:
                        clean_tags.append(tag_str)

                # Ensure standard trending tags exist
                for std_tag in ["#ShopeeVideo", "#ReviewChanThat"]:
                    if len(clean_tags) < 6 and std_tag not in clean_tags:
                        clean_tags.append(std_tag)

                word_count = len(sanitized_voice.split())
                logger.info(f"AI Package generated successfully via {model_name} ({word_count} words voiceover).")
                return ScriptResult(
                    voice_script=sanitized_voice,
                    viral_caption=caption_raw,
                    hashtags=clean_tags
                )
            except Exception as e:
                logger.warning(f"Model {model_name} error: {e}. Trying next model...")

        logger.error("All Gemini AI models failed. Falling back to dynamic template.")
        return None

    def _generate_fallback_hashtags(self, product: Dict[str, Any]) -> List[str]:
        name = product.get("productName", "")
        # Extract main keywords from product name
        words = [w for w in re.findall(r'\b[A-Za-zÀ-ỹ0-9]+\b', name) if len(w) > 2]
        kw1 = words[0].capitalize() if len(words) > 0 else "GiaDung"
        kw2 = words[1].capitalize() if len(words) > 1 else "ThongMinh"
        tag1 = f"#{kw1}{kw2}"
        tag2 = f"#{kw1}"
        
        category = product.get("category", "").lower()
        if "sạc" in name.lower() or "công nghệ" in category:
            tag3, tag4 = "#PhuKienCongNghe", "#TienIchDienThoai"
        elif "áo" in name.lower() or "thời trang" in category:
            tag3, tag4 = "#ThoiTrangNamNu", "#OOTDVietNam"
        elif "nồi" in name.lower() or "gia dụng" in category:
            tag3, tag4 = "#GiaDungThongMinh", "#MeoVatGiaDinh"
        else:
            tag3, tag4 = "#TienIchCuocSong", "#MonDoDangTien"

        return [tag1, tag2, tag3, tag4, "#ShopeeVideo", "#ReviewChanThat"]

    def generate_fallback_script(self, product: Dict[str, Any], user_notes: Optional[str] = None) -> ScriptResult:
        """
        Dynamic high-converting fallback script & viral copy customized to product details.
        Natural KOC vocabulary, 55-68 words (20-25s).
        """
        name = product.get("productName", "món đồ tiện lợi này")
        # Simplify product name for natural speech without truncating words
        short_name = name.split(" - ")[0].split(" | ")[0].strip()
        if len(short_name) > 35:
            words = short_name.split()
            short_name = ""
            for w in words:
                if len(short_name) + len(w) + 1 <= 35:
                    short_name = f"{short_name} {w}".strip()
                else:
                    break

        price = product.get("price", 0)
        formatted_price = f"{price:,} đồng" if (price and price > 1000) else "mức giá cực kỳ hời"
        highlights = product.get("highlights", [])
        category = product.get("category", "")
        
        feature_1 = highlights[0] if len(highlights) > 0 else "thiết kế thông minh tiện lợi"
        feature_2 = highlights[1] if len(highlights) > 1 else "độ hoàn thiện cực kỳ bền bỉ"
        
        # Category-aware pain-point hook with natural KOC tone
        name_low = name.lower()
        cat_low = category.lower()

        if any(k in name_low for k in ["ốp", "case", "phone", "điện thoại"]):
            hook = f"Mấy ông xài điện thoại thì nhất định phải nghía qua mẫu ốp lưng {short_name} siêu đỉnh này nha!"
            viral_caption = "Ốp lưng vừa đẹp vừa bảo vệ máy chống sốc cực tốt! Giá siêu hời bấm góc trái săn deal nha 👇"
        elif any(k in name_low for k in ["ba kích", "rượu", "dược liệu", "thảo dược", "sâm"]):
            hook = f"Bác nào thích đồ ngâm thảo dược chuẩn vị thì dừng lại ba giây xem ngay {short_name} nhé!"
            viral_caption = "Hàng loại 1 chuẩn xịn đậm vị! Giá ưu đãi tận gốc bấm góc trái rinh ngay nha 👇"
        elif any(k in name_low for k in ["túi", "balo", "bag", "ví"]):
            hook = f"Hội chị em mê túi xách đẹp thì nhất định không được bỏ qua mẫu {short_name} sang xịn mịn này!"
            viral_caption = "Form túi cực đẹp diện đi làm hay đi chơi đều xinh! Bấm góc trái xem ngay nha 👇"
        elif any(k in name_low for k in ["kính", "mắt kính", "eyewear"]):
            hook = f"Ai hay đi nắng hoặc ngồi máy tính nhiều thì tham khảo ngay em {short_name} chống tia UV này nhé!"
            viral_caption = "Kính mát chống lóa form ôm cực tôn mặt! Xem ngay kẻo lỡ deal nha 👇"
        elif any(k in name_low for k in ["đồ tập", "yoga", "gym", "active"]):
            hook = f"Chị em đi tập gym yoga đang tìm đồ co giãn tôn dáng thì xem ngay {short_name} nha!"
            viral_caption = "Chất vải co giãn bốn chiều cực êm thoáng mát! Bấm góc trái rinh deal hời nha 👇"
        elif "sạc" in name_low or "công nghệ" in cat_low:
            hook = "Mấy ông xem này, ai đang dùng dây sạc hay đứt gãy thì xem ngay chiếc này!"
            viral_caption = f"Cứu cánh cho ai dùng điện thoại mà dây sạc hay hỏng đứt! Tiện cực kỳ bấm giỏ hàng nha 👇"
        elif "áo" in name_low or "quần" in name_low or "thời trang" in cat_low:
            hook = f"Mấy bạn xem này, chiếc {short_name} mặc lên form dáng vừa chuẩn lại cực kỳ thoải mái luôn!"
            viral_caption = f"Form dáng cực chuẩn mà chất vải mặc nhẹ tênh thoáng mát! Xem ngay kẻo lỡ deal nha 👇"
        elif "nồi" in name_low or "gia dụng" in cat_low:
            hook = "Ai đang chuẩn bị sắm đồ gia dụng thì dừng lại ba giây xem ngay món này!"
            viral_caption = f"Món đồ gia dụng chân ái giúp việc nhà nhàn tênh! Bấm vào giỏ hàng săn voucher ngay nha 👇"
        elif "hút bụi" in name_low or "vệ sinh" in cat_low:
            hook = "Dọn nhà vất vả mất cả tiếng thì phải nghía ngay món bảo bối này nhé!"
            viral_caption = f"Dọn sạch mọi ngóc ngách trong 5 phút! Giá đang cực hời bấm ngay góc trái nhé 👇"
        else:
            hook = f"Nhìn qua tưởng bình thường mà sắm em {short_name} này về mới thấy đỉnh thật sự!"
            viral_caption = f"Món đồ chân ái ai cũng nên có một cái trong phòng! Giá siêu hời bấm góc trái săn deal nha 👇"

        if user_notes:
            notes_insert = f" Đặc biệt còn có {user_notes}."
        else:
            notes_insert = ""

        # 4-5 punchy sentences, ~58-65 words total
        script = (
            f"{hook} "
            f"Điểm đáng tiền nhất là {feature_1}, dùng thực tế lại còn {feature_2}.{notes_insert} "
            f"Chất lượng xịn sò mà giá đang ưu đãi chỉ hơn {formatted_price}, thảo nào lượt mua cao ngất ngưởng. "
            f"Bấm ngay vào giỏ hàng góc trái bên dưới để chốt đơn trợ giá Shopee Video nha!"
        )
        sanitized = sanitize_for_tts(script)
        word_count = len(sanitized.split())
        logger.info(f"Generated High-Converting Fallback Package ({word_count} words).")
        
        hashtags = self._generate_fallback_hashtags(product)
        return ScriptResult(
            voice_script=sanitized,
            viral_caption=viral_caption,
            hashtags=hashtags
        )

    def generate_script(self, product: Dict[str, Any], user_notes: Optional[str] = None) -> ScriptResult:
        """Main entry point: Attempts Gemini API first, falls back smoothly to template."""
        pkg = self.generate_script_with_ai(product, user_notes=user_notes)
        if not pkg:
            pkg = self.generate_fallback_script(product, user_notes=user_notes)
        return pkg

if __name__ == "__main__":
    gen = ScriptGenerator()
    test_prod = {
        "productName": "Quạt Mini Cầm Tay Tích Điện Gấp Gọn Siêu Mát",
        "price": 89000,
        "sales": 4820,
        "category": "Đồ gia dụng thông minh",
        "highlights": [
            "Pin trâu dùng liên tục 8 tiếng, 3 cấp độ gió mạnh",
            "Thiết kế gấp gọn bỏ túi, tích hợp đèn LED ban đêm"
        ]
    }
    res = gen.generate_script(test_prod)
    print("\n[VOICE SCRIPT]:\n", res["voice_script"])
    print("\n[VIRAL CAPTION]:\n", res["viral_caption"])
    print("\n[HASHTAGS]:\n", res["hashtags"])
    print("\n[EVAL AS STRING]:\n", str(res)[:60])
