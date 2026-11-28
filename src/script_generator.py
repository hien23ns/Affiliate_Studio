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

    @property
    def voice_script(self) -> str:
        return self.get("voice_script", "")

    @property
    def viral_caption(self) -> str:
        return self.get("viral_caption", "")

    @property
    def hashtags(self) -> List[str]:
        return self.get("hashtags", [])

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

def extract_natural_product_phrase(raw_name: str, category: str = "") -> str:
    """
    Cleans raw shop name, codes, and English keywords into a natural Vietnamese spoken phrase (3-5 words).
    NEVER includes English shop codes, numbers, or long SEO keyword strings.
    Examples:
      'Áo Croptop Nữ Ôm Body Cổ Tròn Tôn Dáng' -> 'em áo croptop này'
      'MDVN1A Phone Case' -> 'mẫu ốp lưng chống sốc này'
      'BANG BANG BAGS' -> 'em túi xách da thời trang này'
      'Ba Kích Tím Quảng Ninh 9' -> 'ba kích tím ngâm rượu này'
      'Quạt Cầm Tay Mini Tích Điện' -> 'chiếc quạt mini này'
    """
    name_low = raw_name.lower()
    cat_low = category.lower()

    if any(k in name_low for k in ["croptop", "crop top"]):
        return "em áo croptop này"
    elif any(k in name_low for k in ["phone case", "case", "ốp lưng", "op lung", "ốp"]):
        return "mẫu ốp lưng chống sốc này"
    elif any(k in name_low for k in ["ba kích", "bakich"]):
        return "mẻ ba kích tím ngâm rượu này"
    elif any(k in name_low for k in ["bags", "bag", "túi", "balo", "ví"]):
        return "em túi xách da thời trang này"
    elif any(k in name_low for k in ["kính", "kinh", "eyewear", "glasses"]):
        return "em kính mắt chống tia UV này"
    elif any(k in name_low for k in ["quạt", "fan"]):
        return "chiếc quạt mini này"
    elif any(k in name_low for k in ["son", "lipstick"]):
        return "thỏi son này"
    elif any(k in name_low for k in ["kem chống nắng", "sunscreen"]):
        return "tuýp kem chống nắng này"
    elif any(k in name_low for k in ["closet", "váy", "đầm"]):
        return "mẫu váy đầm xinh này"
    elif any(k in name_low for k in ["glow_worm", "áo thun", "hoodie", "streetwear"]):
        return "chiếc áo thun form rộng này"
    elif any(k in name_low for k in ["hobby", "vo tri", "vô tri", "blindbox"]):
        return "món đồ chơi mô hình độc lạ này"
    elif any(k in name_low for k in ["active", "gym", "yoga", "đồ tập"]):
        return "set đồ tập tôn dáng này"
    elif any(k in name_low for k in ["sạc", "cáp"]):
        return "dây cáp sạc nhanh này"
    elif any(k in name_low for k in ["tai nghe", "headphone"]):
        return "chiếc tai nghe không dây này"

    # Generic clean: remove shop codes, trailing numbers, dots, uppercase acronyms
    words = raw_name.split(" - ")[0].split(" | ")[0].strip().split()
    clean_words = []
    for w in words:
        w_low = w.lower()
        if re.match(r'^[A-Za-z0-9]{3,}$', w) and (any(c.isdigit() for c in w) or w.isupper()):
            continue
        if re.match(r'^\d+$', w) or '.vn' in w_low or w_low in ['shop', 'store', 'official', 'vip', 'vn']:
            continue
        clean_words.append(w)

    # Strictly limit to 2-3 core words so entire spoken phrase is only 3-5 words
    short_words = clean_words[:3]
    clean_str = " ".join(short_words).strip()
    if clean_str:
        return f"món {clean_str} này"
    return "món đồ tiện ích này"

class ScriptGenerator:
    """
    Module 3: High-Converting Sales Script & Viral Copy Generator.
    - Uses Google GenAI (gemini-2.5-flash-lite / gemini-2.5-flash) to generate:
      1. voice_script: 18-22s voiceover (50-65 words) without boilerplate or shop codes
      2. viral_caption: Catchy title/short description (<120 chars) personalized to product benefits
      3. hashtags: 6 non-duplicate hashtags (2 product + 2 benefit + 2 trending)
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
        category = product.get("category", "")
        natural_phrase = extract_natural_product_phrase(name, category)
        price = product.get("price", 0)
        sales = product.get("sales", 0)
        highlights = product.get("highlights", [])
        highlights_str = "\n".join([f"- {h}" for h in highlights]) if highlights else "- Thiết kế thông minh, chất lượng cao"
        notes_str = f"\nGhi chú thêm từ người dùng: {user_notes}\n" if user_notes else ""

        price_text = f"{price:,} đ" if (price and price > 1000) else "Đang có trợ giá ưu đãi cực hời hôm nay"

        return f"""
Bạn là một KOC sáng tạo video triệu view trên Shopee Video và TikTok tại Việt Nam.
Hãy sáng tạo nội dung bán hàng hoàn chỉnh cho sản phẩm sau:

- Tên gốc sản phẩm: {name}
- Tên gọi tự nhiên trong video: {natural_phrase}
- Giá bán ưu đãi: {price_text}
- Lượt bán chứng thực: {sales:,} người đã mua
- Điểm nổi bật:
{highlights_str}
{notes_str}

BẮT BUỘC TRẢ VỀ DUY NHẤT MỘT ĐỐI TƯỢNG JSON HỢP LỆ GỒM ĐÚNG 3 TRƯỜNG SAU (không kèm chữ nào khác ngoài JSON):
1. "voice_script": Kịch bản lồng tiếng tiếng Việt cực kỳ tự nhiên, mượt mà, chân thực như bạn thân mách nước:
   - Độ dài: Đúng 50 đến 65 từ tiếng Việt (thời lượng đọc chuẩn 18 đến 22 giây).
   - RÚT GỌN TÊN SẢN PHẨM TRONG LỜI THOẠI: Chỉ được gọi tên sản phẩm bằng cụm từ ngắn gọn 3 đến 5 từ tự nhiên (ví dụ: "{natural_phrase}", "em áo croptop này", "chiếc quạt mini này", "mẫu ốp lưng chống sốc này"). TUYỆT ĐỐI KHÔNG đọc nguyên cả chuỗi tiêu đề SEO dài dòng như "{name}".
   - TUYỆT ĐỐI CẤM nhắc đến các mã shop tiếng Anh, số hiệu như "MDVN1A", "BANG BANG BAGS", "glow_worm", hay các số đuôi như "9", "01". Chỉ gọi tự nhiên bằng "{natural_phrase}".
   - TUYỆT ĐỐI CẤM dùng các cụm từ văn mẫu rập khuôn: "Điểm đáng tiền nhất là...", "Đặc biệt còn có đánh giá...", "Chất lượng xịn sò...", "Món đồ chân ái...", "thảo nào lượt mua cao ngất ngưởng".
   - Kể theo phong cách trải nghiệm thật: Cầm trên tay cảm giác thế nào, giải quyết ngay điều khó chịu gì, giá đang giảm cực tốt ra sao.
   - Kết thúc tự nhiên: "Bấm ngay vào giỏ hàng góc trái bên dưới để săn ưu đãi trợ giá Shopee Video nha!"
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
        models_to_try = ["gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-1.5-flash"]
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
        Natural KOC vocabulary, 50-65 words (18-22s), strictly no boilerplate or shop codes.
        """
        name = product.get("productName", "")
        category = product.get("category", "")
        natural_phrase = extract_natural_product_phrase(name, category)

        price = product.get("price", 0)
        formatted_price = f"{price:,} đồng" if (price and price > 1000) else "mức giá cực kỳ hời"
        
        name_low = name.lower()
        cat_low = category.lower()

        if any(k in name_low for k in ["ốp", "case", "phone", "điện thoại"]):
            script = (
                f"Mấy ông hay làm rơi điện thoại thì nghía ngay {natural_phrase} nha! "
                f"Viền silicon dày dặn bọc trọn cụm camera, cầm cực kỳ đầm tay mà không lo trầy xước. "
                f"Đợt này đang có trợ giá siêu hời chỉ hơn {formatted_price}. "
                f"Bấm ngay vào giỏ hàng góc trái bên dưới để săn deal hời Shopee Video nha!"
            )
            viral_caption = "Ốp lưng vừa đẹp vừa bảo vệ máy chống sốc cực tốt! Giá siêu hời bấm góc trái săn deal nha 👇"
        elif any(k in name_low for k in ["ba kích", "rượu", "dược liệu", "thảo dược", "sâm"]):
            script = (
                f"Bác nào thích đồ ngâm thảo dược chuẩn vị thì xem ngay {natural_phrase} nhé! "
                f"Củ tươi loại một tím lịm, đã được làm sạch và rút lõi sẵn cực kỳ an tâm. "
                f"Ngâm một bình vừa thơm vừa đậm vị, giá ưu đãi tận gốc hôm nay. "
                f"Bấm ngay vào giỏ hàng góc trái bên dưới rinh mẻ tươi chuẩn xịn nha!"
            )
            viral_caption = "Hàng loại 1 chuẩn xịn đậm vị! Giá ưu đãi tận gốc bấm góc trái rinh ngay nha 👇"
        elif any(k in name_low for k in ["túi", "balo", "bag", "ví"]):
            script = (
                f"Hội chị em đang tìm túi xách diện đi làm đi chơi thì xem ngay {natural_phrase} nha! "
                f"Form túi cứng cáp sang xịn, chất da mềm mịn sờ cực êm tay mà chứa đồ thoải mái luôn. "
                f"Đang có voucher trợ giá cực tốt hôm nay. "
                f"Bấm ngay vào giỏ hàng góc trái bên dưới săn deal kẻo lỡ nha!"
            )
            viral_caption = "Form túi cực đẹp diện đi làm hay đi chơi đều xinh! Bấm góc trái xem ngay nha 👇"
        elif any(k in name_low for k in ["kính", "mắt kính", "eyewear"]):
            script = (
                f"Ai hay đi nắng hoặc ngồi máy tính nhiều thì tham khảo ngay {natural_phrase} nhé! "
                f"Tròng kính mát dịu chống lóa cực tốt, gọng ôm sát tôn mặt mà đeo cả ngày không bị cấn tai. "
                f"Giá đang trợ giá siêu ưu đãi chỉ hơn {formatted_price}. "
                f"Bấm ngay vào giỏ hàng góc trái bên dưới săn voucher trợ giá hôm nay nha!"
            )
            viral_caption = "Kính mát chống lóa form ôm cực tôn mặt! Xem ngay kẻo lỡ deal nha 👇"
        elif any(k in name_low for k in ["đồ tập", "yoga", "gym", "active"]):
            script = (
                f"Chị em đi tập gym yoga đang tìm đồ co giãn tôn dáng thì xem ngay {natural_phrase} nha! "
                f"Chất vải co giãn bốn chiều cực êm thoáng khí, mặc lên vừa nhẹ vừa ôm dáng tự tin hẳn. "
                f"Giá đang giảm hời hôm nay. "
                f"Bấm ngay vào giỏ hàng góc trái bên dưới chốt đơn trợ giá Shopee Video nha!"
            )
            viral_caption = "Chất vải co giãn bốn chiều cực êm thoáng mát! Bấm góc trái rinh deal hời nha 👇"
        elif "sạc" in name_low or "công nghệ" in cat_low:
            script = (
                f"Ai dùng điện thoại mà dây sạc hay đứt gãy thì xem ngay {natural_phrase} này nhé! "
                f"Đầu cáp bọc hợp kim chống gãy gập, truyền tải sạc nhanh cực kỳ ổn định và mát máy. "
                f"Giá ưu đãi chỉ hơn {formatted_price}. "
                f"Bấm ngay vào giỏ hàng góc trái bên dưới để săn deal trợ giá nha!"
            )
            viral_caption = f"Cứu cánh cho ai dùng điện thoại mà dây sạc hay hỏng đứt! Tiện cực kỳ bấm giỏ hàng nha 👇"
        elif "áo" in name_low or "quần" in name_low or "thời trang" in cat_low:
            script = (
                f"Mấy bạn xem này, {natural_phrase} mặc lên form dáng vừa chuẩn lại cực kỳ thoải mái luôn! "
                f"Chất vải mềm mịn thấm hút mồ hôi tốt, giặt máy thoải mái không lo bai dão. "
                f"Giá đang trợ giá chỉ hơn {formatted_price}. "
                f"Bấm ngay vào giỏ hàng góc trái bên dưới săn deal nha!"
            )
            viral_caption = f"Form dáng cực chuẩn mà chất vải mặc nhẹ tênh thoáng mát! Xem ngay kẻo lỡ deal nha 👇"
        else:
            script = (
                f"Nhìn qua tưởng bình thường mà sắm {natural_phrase} về dùng thực tế mới thấy đỉnh mọi người ơi! "
                f"Thiết kế thông minh, độ hoàn thiện chắc chắn và giải quyết công việc siêu nhàn. "
                f"Giá đang ưu đãi trợ giá chỉ hơn {formatted_price}. "
                f"Bấm ngay vào giỏ hàng góc trái bên dưới để chốt đơn Shopee Video nha!"
            )
            viral_caption = f"Món đồ chân ái ai cũng nên có! Giá siêu hời bấm góc trái săn deal nha 👇"

        sanitized = sanitize_for_tts(script)
        word_count = len(sanitized.split())
        logger.info(f"Generated Authentic KOC Fallback Script ({word_count} words).")
        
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
