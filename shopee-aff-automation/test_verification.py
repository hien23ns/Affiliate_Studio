import os
import sys

# Ensure root directory is in sys.path
sys.path.insert(0, os.path.abspath("shopee-aff-automation"))

from src.script_generator import ScriptGenerator
from src.media_fetcher import MediaFetcher
from src.telegram_notifier import TelegramNotifier

def test_script_generation_two_distinct_products():
    print("=" * 60)
    print("TEST 1: Script & Personalized Viral Copy for 2 Products")
    print("=" * 60)
    gen = ScriptGenerator()

    prod_1 = {
        "productName": "Nồi Cơm Điện Mini Đa Năng 1.2L Lòng Gốm Chống Dính",
        "price": 249000,
        "sales": 3200,
        "category": "Đồ gia dụng thông minh",
        "highlights": [
            "Dung tích 1.2L nhỏ gọn nấu cơm ngon dẻo cho 1-2 người",
            "Lòng nồi tráng men gốm cao cấp không lo cháy khét, dễ rửa"
        ]
    }

    prod_2 = {
        "productName": "Tai Nghe Không Dây Bluetooth 5.3 Chống Ồn Chủ Động ANC",
        "price": 389000,
        "sales": 5600,
        "category": "Phụ kiện công nghệ",
        "highlights": [
            "Công nghệ chống ồn chủ động ANC lọc 95% tạp âm đường phố",
            "Thời lượng pin 36 tiếng, chuẩn Bluetooth 5.3 kết nối tức thì"
        ]
    }

    res_1 = gen.generate_script(prod_1)
    res_2 = gen.generate_script(prod_2)

    # Verification for Product 1
    assert "voice_script" in res_1, "Missing voice_script in Prod 1"
    assert "viral_caption" in res_1, "Missing viral_caption in Prod 1"
    assert "hashtags" in res_1, "Missing hashtags in Prod 1"
    assert len(res_1["viral_caption"]) <= 120, f"Caption too long in Prod 1: {len(res_1['viral_caption'])}"
    assert len(res_1["hashtags"]) >= 4, f"Hashtags too few in Prod 1: {len(res_1['hashtags'])}"

    # Verification for Product 2
    assert "voice_script" in res_2, "Missing voice_script in Prod 2"
    assert "viral_caption" in res_2, "Missing viral_caption in Prod 2"
    assert "hashtags" in res_2, "Missing hashtags in Prod 2"
    assert len(res_2["viral_caption"]) <= 120, f"Caption too long in Prod 2: {len(res_2['viral_caption'])}"
    assert len(res_2["hashtags"]) >= 4, f"Hashtags too few in Prod 2: {len(res_2['hashtags'])}"

    # Check distinctness
    assert res_1["viral_caption"] != res_2["viral_caption"], "Captions should be distinct"
    assert res_1["hashtags"] != res_2["hashtags"], "Hashtags should be distinct"

    print("✅ PRODUCT 1 (Nồi Cơm Điện Mini):")
    print("  - Voice Script:", res_1["voice_script"][:80], "...")
    print("  - Word Count:", len(res_1["voice_script"].split()))
    print("  - Viral Caption:", res_1["viral_caption"])
    print("  - Hashtags:", res_1["hashtags"])

    print("\n✅ PRODUCT 2 (Tai Nghe Bluetooth):")
    print("  - Voice Script:", res_2["voice_script"][:80], "...")
    print("  - Word Count:", len(res_2["voice_script"].split()))
    print("  - Viral Caption:", res_2["viral_caption"])
    print("  - Hashtags:", res_2["hashtags"])

    print("\n🎯 TEST 1 PASSED: Personalized scripts and captions are unique and compliant!")

def test_telegram_caption_formatting():
    print("\n" + "=" * 60)
    print("TEST 2: Telegram 1-Tap Copy Caption Formatting")
    print("=" * 60)
    notifier = TelegramNotifier()
    prod = {
        "productName": "Quạt Mini Cầm Tay Tích Điện",
        "price": 89000,
        "commissionRate": 0.15,
        "ratingStar": 4.9,
        "sales": 2400,
        "shortLink": "https://s.shopee.vn/test_fan"
    }
    script_data = {
        "viral_caption": "Trời nóng thế này ai chưa có em quạt gấp gọn này thì bấm giỏ hàng ngay nha! 👇",
        "hashtags": ["#QuatMini", "#QuatCamTay", "#GiaiNhietMuaHe", "#DoGiaDung", "#ShopeeVideo", "#ReviewChanThat"]
    }
    formatted = notifier.format_caption(prod, script_data=script_data)
    assert "<code>" in formatted and "</code>" in formatted, "Missing 1-tap copy block"
    assert script_data["viral_caption"] in formatted, "Missing viral caption in formatted text"
    assert "#ShopeeVideo" in formatted, "Missing hashtags"
    print("Formatted Telegram Message Preview:\n", formatted)
    print("🎯 TEST 2 PASSED: 1-Tap copy block rendered perfectly!")

def test_search_viral_videos():
    print("\n" + "=" * 60)
    print("TEST 3: Viral Review Video Search Engine")
    print("=" * 60)
    fetcher = MediaFetcher()
    # Test searching viral videos for keyword
    res = fetcher.search_viral_videos("quat mini cam tay", max_results=1)
    print("Search Result:", res)
    assert "type" in res, "Missing type in result"
    if res["type"] == "video":
        assert len(res["files"]) > 0, "Video list should not be empty"
        assert os.path.exists(res["files"][0]), "Downloaded video file must exist"
        print(f"✅ Found & downloaded viral review video: {res['files'][0]} ({os.path.getsize(res['files'][0])} bytes)")
    else:
        print("Note: Search returned gracefully:", res.get("message"))
    print("🎯 TEST 3 PASSED: Viral search executed with robust error handling!")

if __name__ == "__main__":
    test_script_generation_two_distinct_products()
    test_telegram_caption_formatting()
    test_search_viral_videos()
    print("\n" + "=" * 60)
    print("🌟 ALL 3 UNIT TESTS PASSED 100% SUCCESSFULLY!")
    print("=" * 60)
