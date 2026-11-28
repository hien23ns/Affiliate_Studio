import os
import sys
import argparse
import logging
from dotenv import load_dotenv

from src.hunt_products import ShopeeHunter
from src.media_fetcher import MediaFetcher
from src.script_generator import ScriptGenerator
from src.video_builder import VideoBuilder
from src.telegram_notifier import TelegramNotifier

# Setup pretty logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("PipelineController")

def run_pipeline(
    mock_mode: bool = False,
    keyword: str = None,
    product_url: str = None,
    limit: int = 1,
    skip_telegram: bool = False
):
    """
    Main Autonomous Pipeline Flow:
    1. Hunt Product or Resolve Direct Link (src/hunt_products.py)
    2. Download Media / Videos / Images (src/media_fetcher.py)
    3. Generate High-Converting Sales Script (src/script_generator.py)
    4. Build 1080x1920 AI Video (Mashup or Slideshow) with FFmpeg & Hardsubs (src/video_builder.py)
    5. Deliver Video & Metadata to Telegram & Update Registry (src/telegram_notifier.py)
    """
    load_dotenv()
    logger.info("==================================================================")
    logger.info("🚀 STARTING AUTOMATED SHOPEE AFFILIATE VIDEO PIPELINE")
    logger.info(f"   Mode: {'MOCK / FALLBACK' if mock_mode else 'LIVE PRODUCTION'}")
    logger.info("==================================================================")

    # Step 1: Hunt or Resolve Product
    hunter = ShopeeHunter(mock_mode=mock_mode)

    if product_url:
        logger.info(f"Resolving product from direct URL: {product_url}")
        product = hunter.resolve_shopee_link(product_url, sub_ids=["cli_run"])
    else:
        keywords_list = [keyword.strip()] if keyword else None
        product = hunter.hunt_best_product(keywords=keywords_list)

    if not product:
        logger.error("❌ Pipeline terminated: No eligible products found.")
        sys.exit(1)

    logger.info(f"🎯 Target Product: {product['productName']} (ID: {product.get('itemId')})")
    logger.info(f"🔗 Affiliate Link: {product.get('shortLink')}")

    # Step 2: Fetch Media (Videos from manual_links.txt or Images)
    fetcher = MediaFetcher()
    media_info = fetcher.fetch_media_for_product(product)
    logger.info(f"📦 Fetched Media: {media_info['type'].upper()} ({len(media_info['files'])} files)")

    # Step 3: Generate Script
    script_gen = ScriptGenerator()
    script = script_gen.generate_script(product)
    logger.info(f"📝 Sales Script ({len(str(script).split())} words):\n{script}")

    # Step 4: Build Video
    voice = os.getenv("EDGE_TTS_VOICE", "vi-VN-HoaiMyNeural")
    rate = os.getenv("EDGE_TTS_RATE", "+10%")
    builder = VideoBuilder(voice=voice, rate=rate)
    video_path = builder.build_video(product, script, media_info)
    logger.info(f"✅ Video Rendered: {video_path}")

    # Step 5: Telegram Notification & History Update
    if not skip_telegram:
        notifier = TelegramNotifier()
        notifier.send_video(video_path, product, script_data=script)
    else:
        logger.info("Telegram notification skipped (--skip-telegram).")

    logger.info("==================================================================")
    logger.info("🎉 PIPELINE COMPLETED SUCCESSFULLY!")
    logger.info(f"   Output File: {video_path}")
    logger.info("==================================================================")
    return video_path

def main():
    parser = argparse.ArgumentParser(description="Shopee Affiliate Autonomous Video Engine")
    parser.add_argument("--bot", action="store_true", help="Start continuous interactive 2-way Telegram Bot listener")
    parser.add_argument("--bot-once", action="store_true", help="Process pending Telegram updates once and exit (for GitHub Actions / Cron)")
    parser.add_argument("--bot-session", type=int, default=0, help="Listen for N minutes continuously then exit (for GitHub Actions)")
    parser.add_argument("--mock", action="store_true", help="Force mock mode using sample_products.json")
    parser.add_argument("--keyword", type=str, default=None, help="Target search keyword")
    parser.add_argument("--url", type=str, default=None, help="Direct Shopee product URL to build video for")
    parser.add_argument("--limit", type=int, default=1, help="Number of products to process")
    parser.add_argument("--skip-telegram", action="store_true", help="Do not send video to Telegram")

    args = parser.parse_args()

    if args.bot:
        from src.telegram_bot_listener import start_bot_listener
        start_bot_listener(once=False)
    elif args.bot_once:
        from src.telegram_bot_listener import start_bot_listener
        start_bot_listener(once=True)
    elif args.bot_session > 0:
        from src.telegram_bot_listener import start_bot_listener
        start_bot_listener(session_minutes=args.bot_session)
    else:
        run_pipeline(
            mock_mode=args.mock,
            keyword=args.keyword,
            product_url=args.url,
            limit=args.limit,
            skip_telegram=args.skip_telegram
        )

if __name__ == "__main__":
    main()
