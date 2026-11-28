import os
import json
import subprocess
import logging
from typing import Dict, List, Optional, Any
import requests

logger = logging.getLogger("MediaFetcher")

class MediaFetcher:
    """
    Module 2: Media Fetcher & Multi-Source Asset Handler.
    - Priority 1: Downloads watermark-free review videos from Douyin/TikTok/Shopee via yt-dlp
      into assets/raw/videos/. Configures browser User-Agent & cookie fallback.
    - Priority 2: Downloads multiple clean, high-resolution product images into assets/raw/images/.
    - Priority 3: Fallback image synthesis using pure FFmpeg if remote resources are unreachable.
    """
    def __init__(self, base_dir: Optional[str] = None):
        if base_dir is None:
            self.base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        else:
            self.base_dir = base_dir

        self.raw_videos_dir = os.path.join(self.base_dir, "assets", "raw", "videos")
        self.raw_images_dir = os.path.join(self.base_dir, "assets", "raw", "images")
        os.makedirs(self.raw_videos_dir, exist_ok=True)
        os.makedirs(self.raw_images_dir, exist_ok=True)

    def clean_raw_directories(self):
        """Purges old files in raw images and videos folders to prevent asset leakage across runs."""
        logger.info("Purging temporary raw media directories...")
        for folder in [self.raw_images_dir, self.raw_videos_dir]:
            if os.path.exists(folder):
                for fname in os.listdir(folder):
                    if fname.startswith("."):
                        continue
                    fpath = os.path.join(folder, fname)
                    try:
                        if os.path.isfile(fpath):
                            os.remove(fpath)
                    except Exception as e:
                        logger.warning(f"Could not delete stale file {fpath}: {e}")

    def check_manual_video_links(self, item_id: str) -> List[str]:
        """Checks manual_links.txt for custom video links (Douyin / TikTok / Shopee)."""
        manual_path = os.path.join(self.base_dir, "manual_links.txt")
        if not os.path.exists(manual_path):
            return []

        matched_urls: List[str] = []
        try:
            with open(manual_path, "r", encoding="utf-8") as f:
                lines = [line.strip() for line in f if line.strip() and not line.startswith("#")]

            for line in lines:
                if "|" in line:
                    parts = line.split("|", 1)
                    if parts[0].strip() == str(item_id):
                        matched_urls.append(parts[1].strip())
                elif line.startswith("http"):
                    matched_urls.append(line)
        except Exception as e:
            logger.warning(f"Error reading manual_links.txt: {e}")

        return matched_urls

    def is_valid_video_file(self, file_path: str) -> bool:
        """Verifies with ffprobe that file exists and contains at least one video stream."""
        if not os.path.exists(file_path) or os.path.getsize(file_path) < 10240:
            return False
        cmd = [
            "ffprobe", "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=codec_type",
            "-of", "csv=p=0",
            file_path
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            return "video" in res.stdout.strip().lower()
        except Exception:
            return False

    def download_tiktok_via_tikwm(self, video_url: str, item_id: str, index: int = 0) -> Optional[Dict[str, Any]]:
        """
        Primary TikTok/Douyin Downloader using TikWM Mobile Endpoint.
        - Bypasses web anti-scraping and TikTok Shop restrictions.
        - Returns watermark-free MP4 or downloaded photo post slides.
        """
        logger.info(f"Fetching TikTok/Douyin via TikWM Mobile API: {video_url}")
        api_url = "https://www.tikwm.com/api/"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        }

        try:
            resp = requests.post(api_url, data={"url": video_url, "hd": 1}, headers=headers, timeout=15)
            if resp.status_code == 200:
                res_json = resp.json()
                if res_json.get("code") == 0:
                    data = res_json.get("data", {})

                    # Check 1: TikTok Photo Post (Slide / Album ảnh)
                    images = data.get("images", [])
                    if images and isinstance(images, list) and len(images) > 0:
                        logger.info(f"TikWM identified TikTok Photo Album with {len(images)} slides.")
                        downloaded_imgs: List[str] = []
                        for i, img_url in enumerate(images[:6]):
                            target_img = os.path.join(self.raw_images_dir, f"{item_id}_slide_{i}.jpg")
                            try:
                                ir = requests.get(img_url, headers=headers, timeout=12)
                                if ir.status_code == 200 and len(ir.content) > 5000:
                                    with open(target_img, "wb") as f:
                                        f.write(ir.content)
                                    downloaded_imgs.append(target_img)
                                    logger.info(f"Downloaded TikTok slide [{i+1}/{len(images)}]: {target_img}")
                            except Exception as ie:
                                logger.warning(f"Failed downloading TikTok slide image {i}: {ie}")

                        if downloaded_imgs:
                            return {"type": "images", "files": downloaded_imgs}

                    # Check 2: MP4 Video (Normal post or Shop review video)
                    play_url = data.get("hdplay") or data.get("play")
                    if play_url:
                        target_file = os.path.join(self.raw_videos_dir, f"{item_id}_v_{index}.mp4")
                        logger.info(f"Downloading watermark-free MP4 from TikWM: {play_url[:60]}...")
                        vr = requests.get(play_url, headers=headers, stream=True, timeout=30)
                        if vr.status_code == 200:
                            with open(target_file, "wb") as f:
                                for chunk in vr.iter_content(chunk_size=65536):
                                    if chunk:
                                        f.write(chunk)
                            if self.is_valid_video_file(target_file):
                                logger.info(f"Successfully downloaded TikTok video via TikWM: {target_file} ({os.path.getsize(target_file)} bytes)")
                                return {"type": "video", "file": target_file}
                            else:
                                logger.warning("TikWM video downloaded but failed stream validation.")
                else:
                    logger.warning(f"TikWM returned status code {res_json.get('code')}: {res_json.get('msg')}")
        except Exception as e:
            logger.warning(f"TikWM API exception: {e}. Falling back to yt-dlp...")

        return None

    def download_video_via_ytdlp(self, video_url: str, item_id: str, index: int = 0) -> Optional[str]:
        """
        Downloads watermark-free video using yt-dlp CLI with anti-block headers
        and browser cookie fallback for Douyin / TikTok.
        Ensures output contains a valid video stream.
        """
        target_file = os.path.join(self.raw_videos_dir, f"{item_id}_v_{index}.mp4")
        logger.info(f"Downloading video [{index+1}] via yt-dlp: {video_url}")

        cookies_file = os.path.join(self.base_dir, "cookies.txt")
        ua = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
        referer = "https://www.douyin.com/" if ("douyin" in video_url) else "https://www.tiktok.com/"

        # Format priority: ensure video stream is selected
        format_spec = "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bestvideo+bestaudio/best[vcodec!=none]/best"

        base_cmd = [
            "yt-dlp",
            "--no-playlist",
            "--format", format_spec,
            "--output", target_file,
            "--user-agent", ua,
            "--referer", referer,
            "--no-warnings"
        ]

        # Check for cookies.txt
        if os.path.exists(cookies_file):
            base_cmd.extend(["--cookies", cookies_file])

        # Attempt 1: Standard download
        try:
            res = subprocess.run(base_cmd + [video_url], capture_output=True, text=True, timeout=120)
            if res.returncode == 0 and self.is_valid_video_file(target_file):
                logger.info(f"Successfully downloaded video: {target_file} ({os.path.getsize(target_file)} bytes)")
                return target_file
            else:
                logger.warning(f"yt-dlp standard attempt failed or file has no video stream. Stderr: {res.stderr[:200]}")
        except FileNotFoundError:
            logger.warning("yt-dlp not found on system PATH. Skipping video download.")
            return None
        except Exception as e:
            logger.warning(f"yt-dlp execution error: {e}")

        # Attempt 2: Fallback using chrome browser cookies if Douyin/TikTok blocks
        if "douyin" in video_url or "tiktok" in video_url:
            logger.info("Attempting fallback with --cookies-from-browser chrome...")
            try:
                cmd_fallback = base_cmd + ["--cookies-from-browser", "chrome", video_url]
                res_fb = subprocess.run(cmd_fallback, capture_output=True, text=True, timeout=120)
                if res_fb.returncode == 0 and self.is_valid_video_file(target_file):
                    logger.info(f"Successfully downloaded video via Chrome cookies: {target_file}")
                    return target_file
            except Exception as fb_err:
                logger.warning(f"Chrome cookie fallback also failed: {fb_err}")

        # Attempt 3: General fallback without format restrictions
        try:
            cmd_loose = [
                "yt-dlp", "--no-playlist",
                "--output", target_file,
                "--user-agent", ua,
                "--referer", referer,
                "--no-warnings",
                video_url
            ]
            res_loose = subprocess.run(cmd_loose, capture_output=True, text=True, timeout=120)
            if res_loose.returncode == 0 and self.is_valid_video_file(target_file):
                logger.info(f"Successfully downloaded video via loose format fallback: {target_file}")
                return target_file
        except Exception:
            pass

        return None

    def search_and_download_product_images(self, keyword: str, item_id: str = "sample", max_count: int = 5) -> List[str]:
        """
        Scrapes authentic high-resolution product photos from Shopee CDN via Bing Image search.
        Guarantees that video will ALWAYS feature real, stunning product visuals instead of blank backgrounds!
        """
        import urllib.request
        import urllib.parse
        import re

        clean_kw = keyword.strip()
        logger.info(f"Searching authentic product images for: '{clean_kw}'...")
        query = urllib.parse.quote(f"{clean_kw} shopee")
        url = f"https://www.bing.com/images/search?q={query}&form=HDRSC2&first=1"
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        }

        found_urls = []
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
                murls = re.findall(r'murl&quot;:&quot;(http[^&]+)&quot;', html)
                if not murls:
                    murls = re.findall(r'"murl":"(http[^"]+)"', html)

                # Prioritize high-res Shopee images (down-vn.img.susercontent.com)
                shopee_urls = [u for u in murls if "susercontent.com" in u or "shopee" in u]
                other_urls = [u for u in murls if any(ext in u.lower() for ext in ['.jpg', '.jpeg', '.png', '.webp']) and u not in shopee_urls]
                found_urls = (shopee_urls + other_urls)[:max_count]
        except Exception as e:
            logger.warning(f"Image search exception for '{clean_kw}': {e}")

        # Download found images
        downloaded = []
        for idx, img_url in enumerate(found_urls):
            target_file = os.path.join(self.raw_images_dir, f"{item_id}_searched_{idx}.jpg")
            try:
                r = requests.get(img_url, headers=headers, timeout=12)
                if r.status_code == 200 and len(r.content) > 5000:
                    with open(target_file, "wb") as f:
                        f.write(r.content)
                    downloaded.append(target_file)
                    logger.info(f"Downloaded real product photo [{idx+1}/{len(found_urls)}]: {target_file} ({len(r.content)} bytes)")
            except Exception as dl_e:
                logger.warning(f"Could not download image from {img_url[:60]}: {dl_e}")

        logger.info(f"Collected {len(downloaded)} real product photos for '{clean_kw}'.")
        return downloaded

    def download_product_images(self, product: Dict[str, Any]) -> List[str]:
        """Downloads images from product['imageUrls'] or product['imageUrl'] into assets/raw/images/."""
        item_id = str(product.get("itemId", "sample"))
        urls: List[str] = product.get("imageUrls", [])
        if not urls and product.get("imageUrl"):
            urls = [product["imageUrl"]]

        downloaded_images: List[str] = []
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        }

        for idx, url in enumerate(urls[:5]):
            target_path = os.path.join(self.raw_images_dir, f"{item_id}_img_{idx}.jpg")
            try:
                resp = requests.get(url, headers=headers, timeout=12)
                if resp.status_code == 200 and len(resp.content) > 5000:
                    with open(target_path, "wb") as f:
                        f.write(resp.content)
                    downloaded_images.append(target_path)
                    logger.info(f"Downloaded image [{idx+1}/{len(urls)}]: {target_path} ({len(resp.content)} bytes)")
            except Exception as e:
                logger.warning(f"Could not download image from {url}: {e}")

        # If no explicit image URLs, auto-search and download real product photos
        if not downloaded_images and product.get("productName"):
            p_name = product.get("productName")
            downloaded_images = self.search_and_download_product_images(p_name, item_id=item_id, max_count=5)

        return downloaded_images

    def generate_fallback_slide_images(self, product: Dict[str, Any], count: int = 3) -> List[str]:
        """
        Pure FFmpeg Fallback: Generates aesthetic vertical 1080x1920 slide images
        with modern dark gradients if external image downloads fail.
        """
        item_id = str(product.get("itemId", "sample"))
        logger.info(f"Synthesizing {count} fallback slides with FFmpeg for {item_id}...")

        colors = ["0x1A1A24", "0x2A1B28", "0x162A2C", "0x2D2118"]
        slides: List[str] = []

        for i in range(count):
            out_file = os.path.join(self.raw_images_dir, f"{item_id}_fallback_slide_{i}.jpg")
            bg_color = colors[i % len(colors)]
            cmd = [
                "ffmpeg", "-y",
                "-f", "lavfi",
                "-i", f"color=c={bg_color}:s=1080x1920:d=1",
                "-frames:v", "1",
                out_file
            ]
            try:
                res = subprocess.run(cmd, capture_output=True, timeout=15)
                if res.returncode == 0 and os.path.exists(out_file):
                    slides.append(out_file)
            except Exception as e:
                logger.error(f"FFmpeg fallback generation error: {e}")

        logger.info(f"Generated {len(slides)} fallback slide images.")
        return slides

    def fetch_media_for_product(
        self,
        product: Dict[str, Any],
        direct_video_urls: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Orchestrates multi-source media fetching:
        1. Always purges stale raw media folders first.
        2. If user explicitly provided video URLs, downloads them. If all fail, fails loudly!
        3. If no video URLs were requested, downloads clean product images.
        """
        item_id = str(product.get("itemId", "sample"))

        # Step 0: Clean directories so past runs NEVER bleed into current run
        self.clean_raw_directories()

        # Step 1: Collect video candidates
        candidate_video_urls: List[str] = []
        if direct_video_urls:
            candidate_video_urls.extend(direct_video_urls)

        # Check manual_links.txt if no direct video urls provided
        if not candidate_video_urls:
            manual_urls = self.check_manual_video_links(item_id)
            if manual_urls:
                candidate_video_urls.extend(manual_urls)

        # Step 2: Download media from video links
        downloaded_videos: List[str] = []
        downloaded_slides: List[str] = []

        if candidate_video_urls:
            for v_idx, v_url in enumerate(candidate_video_urls):
                # Priority 1: TikWM Mobile Endpoint if TikTok or Douyin
                if "tiktok.com" in v_url or "douyin.com" in v_url:
                    tw_res = self.download_tiktok_via_tikwm(v_url, item_id, index=v_idx)
                    if tw_res:
                        if tw_res.get("type") == "video":
                            downloaded_videos.append(tw_res["file"])
                            continue
                        elif tw_res.get("type") == "images":
                            downloaded_slides.extend(tw_res["files"])
                            continue

                # Priority 2: yt-dlp fallback
                vid_path = self.download_video_via_ytdlp(v_url, item_id, index=v_idx)
                if vid_path:
                    downloaded_videos.append(vid_path)

            # If user explicitly requested video reviews, but ALL downloads failed:
            if not downloaded_videos and not downloaded_slides and direct_video_urls:
                logger.error(f"User requested video reviews from {direct_video_urls} but none produced valid media.")
                return {
                    "type": "error",
                    "error": "VIDEO_DOWNLOAD_FAILED",
                    "message": (
                        "❌ <b>Không thể tải video từ link TikTok/Douyin bạn đã gửi.</b>\n\n"
                        "⚠️ <i>Nguyên nhân phổ biến:</i>\n"
                        "• Video ở chế độ riêng tư, đã bị xóa hoặc giới hạn quốc gia\n"
                        "• Nền tảng tạm thời chặn IP tải xuống\n\n"
                        "💡 <b>Cách xử lý đơn giản nhất:</b>\n"
                        "1. Thử gửi 1 link video review khác trên TikTok/Douyin, HOẶC\n"
                        "2. <b>Gửi trực tiếp file video từ điện thoại vào khung chat này (kèm link Shopee trong caption)!</b>"
                    )
                }

        if downloaded_videos:
            logger.info(f"Collected {len(downloaded_videos)} raw review videos for {item_id}.")
            return {"type": "video", "files": downloaded_videos}

        if downloaded_slides:
            logger.info(f"Collected {len(downloaded_slides)} TikTok photo slides for {item_id}.")
            return {"type": "images", "files": downloaded_slides}

        # Step 3: Download product images (only when no direct video was requested)
        images = self.download_product_images(product)
        if len(images) >= 1:
            return {"type": "images", "files": images}

        # Step 4: Fallback synthesis with FFmpeg
        logger.warning(f"No media found for {item_id}. Triggering FFmpeg fallback slides.")
        fallback_images = self.generate_fallback_slide_images(product, count=3)
        return {"type": "images", "files": fallback_images}

    def search_viral_videos(self, keyword: str, max_results: int = 1) -> Dict[str, Any]:
        """
        Searches and downloads high-converting, viral review videos by product keyword.
        Picks the single most viral, consistent review video (max_results=1) to ensure
        100% homogeneous product appearance (same color, same model) across the final cut.
        """
        clean_kw = keyword.strip()
        logger.info(f"Searching viral review videos for keyword: '{clean_kw}'...")
        downloaded_videos: List[str] = []

        import unicodedata
        def _strip_accents(s: str) -> str:
            nfkd = unicodedata.normalize('NFKD', s)
            return ''.join([c for c in nfkd if not unicodedata.combining(c)]).replace('đ', 'd').replace('Đ', 'D')

        clean_kw_no = _strip_accents(clean_kw)
        kw_tokens = [w.lower() for w in clean_kw_no.split() if len(w) > 2]

        # Attempt 1: TikWM feed/search endpoint
        try:
            api_url = "https://www.tikwm.com/api/feed/search"
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://www.tikwm.com/"
            }
            payload = {
                "keywords": clean_kw,
                "count": 10,
                "cursor": 0,
                "HD": 1
            }
            resp = requests.post(api_url, data=payload, headers=headers, timeout=12)
            if resp.status_code == 200:
                res_json = resp.json()
                if res_json.get("code") == 0:
                    raw_videos = res_json.get("data", {}).get("videos", [])
                    logger.info(f"TikWM feed search returned {len(raw_videos)} raw videos.")
                    
                    # Filter for 15-45s duration
                    candidate_videos = [v for v in raw_videos if 15 <= int(v.get("duration", 0)) <= 45]
                    # If none strictly between 15-45s, relax to 10-60s
                    if not candidate_videos:
                        candidate_videos = [v for v in raw_videos if 10 <= int(v.get("duration", 0)) <= 60]

                    # Strict Relevance Filter on TikWM: Must match product keywords in title
                    relevant_tikwm = []
                    for v in candidate_videos:
                        v_title = _strip_accents((v.get("title") or "").lower())
                        if any(tok in v_title for tok in kw_tokens):
                            relevant_tikwm.append(v)
                        else:
                            logger.info(f"Skipping TikWM video with mismatch title: '{v.get('title')}'")
                    candidate_videos = relevant_tikwm

                    # Sort by digg_count (likes) descending
                    candidate_videos.sort(key=lambda x: int(x.get("digg_count", 0)), reverse=True)

                    for idx, v_info in enumerate(candidate_videos[:max_results]):
                        play_url = v_info.get("hdplay") or v_info.get("play") or v_info.get("wmplay")
                        if not play_url:
                            v_id = v_info.get("video_id")
                            if v_id:
                                v_url = f"https://www.tiktok.com/@tiktok/video/{v_id}"
                                res_single = self.download_tiktok_via_tikwm(v_url, item_id="viral_search", index=idx)
                                if res_single and res_single.get("file"):
                                    downloaded_videos.append(res_single["file"])
                                    continue

                        if play_url:
                            target_file = os.path.join(self.raw_videos_dir, f"viral_search_v_{idx}.mp4")
                            try:
                                vr = requests.get(play_url, headers=headers, stream=True, timeout=30)
                                if vr.status_code == 200:
                                    with open(target_file, "wb") as f:
                                        for chunk in vr.iter_content(chunk_size=65536):
                                             if chunk:
                                                f.write(chunk)
                                    if self.is_valid_video_file(target_file):
                                        logger.info(f"Downloaded viral TikTok video [{idx+1}]: {target_file}")
                                        downloaded_videos.append(target_file)
                            except Exception as dl_err:
                                logger.warning(f"Error downloading viral video from {play_url[:50]}: {dl_err}")

                    if downloaded_videos:
                        return {"type": "video", "files": downloaded_videos, "source": "tikwm_search"}
        except Exception as e:
            logger.warning(f"TikWM feed search error: {e}. Engaging yt-dlp fallback search...")

        # Attempt 2: Fallback using fast yt-dlp search
        logger.info(f"Engaging yt-dlp review video search for: '{clean_kw}' (unaccented: '{clean_kw_no}')...")
        try:
            # Focused fast search queries (1-2 queries max for lightning speed & low RAM)
            search_queries = [
                f"{clean_kw_no} review shorts",
                f"{clean_kw} review"
            ]
            for query in search_queries:
                cmd_dump = [
                    "yt-dlp",
                    "--dump-json",
                    "--flat-playlist",
                    "--default-search", "ytsearch6",
                    query
                ]
                res_dump = subprocess.run(cmd_dump, capture_output=True, text=True, timeout=20)
                if res_dump.returncode == 0 and res_dump.stdout.strip():
                    items = []
                    for line in res_dump.stdout.strip().split("\n"):
                        if not line.strip():
                            continue
                        try:
                            item_data = json.loads(line)
                            dur = int(item_data.get("duration") or 0)
                            items.append((dur, item_data))
                        except Exception:
                            continue

                    # Strict Relevance Filter: Video title MUST contain at least one meaningful keyword from the product!
                    # Prevents unrelated videos (like pet dogs, random vlogs) from ever being downloaded!
                    kw_tokens = [w.lower() for w in clean_kw_no.split() if len(w) > 2]
                    relevant_items = []
                    for dur, it in items:
                        v_title = (it.get("title") or "").lower()
                        v_title_no = _strip_accents(v_title)
                        if any(tok in v_title_no for tok in kw_tokens):
                            relevant_items.append((dur, it))
                        else:
                            logger.info(f"Skipping irrelevant search video: '{it.get('title')}'")

                    if not relevant_items:
                        logger.warning(f"No video search results closely matched '{clean_kw}'.")
                        continue

                    # Tier 1: Real vertical shorts (12s to 65s)
                    valid_items = [(dur, it) for dur, it in relevant_items if 12 <= dur <= 65]
                    # Tier 2: Shortest available clips (10s to 120s)
                    if not valid_items:
                        valid_items = sorted([(dur, it) for dur, it in relevant_items if 10 <= dur <= 120], key=lambda x: x[0])
                    # Tier 3: Up to 180s max
                    if not valid_items:
                        valid_items = sorted([(dur, it) for dur, it in relevant_items if 10 <= dur <= 180], key=lambda x: x[0])

                    for idx, (dur, it) in enumerate(valid_items[:max_results]):
                        v_url = it.get("url") or it.get("webpage_url")
                        if v_url:
                            v_target = os.path.join(self.raw_videos_dir, f"viral_ytdlp_v_{len(downloaded_videos)}.mp4")
                            dl_cmd = [
                                "yt-dlp",
                                "--no-playlist",
                                "--format", "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/best[ext=mp4]/best",
                                "--output", v_target,
                                "--max-filesize", "25M",
                                "--no-warnings"
                            ]
                            # Only trim if video is longer than 65s
                            if dur > 65:
                                dl_cmd.extend(["--download-sections", "*00:00:05-00:00:35"])
                            dl_cmd.append(v_url)

                            dl_res = subprocess.run(dl_cmd, capture_output=True, text=True, timeout=45)
                            # Retry with loose format if strict format failed
                            if dl_res.returncode != 0 or not self.is_valid_video_file(v_target):
                                dl_cmd_loose = [
                                    "yt-dlp",
                                    "--no-playlist",
                                    "--format", "bestvideo+bestaudio/best",
                                    "--output", v_target,
                                    "--max-filesize", "25M",
                                    "--no-warnings"
                                ]
                                if dur > 65:
                                    dl_cmd_loose.extend(["--download-sections", "*00:00:05-00:00:35"])
                                dl_cmd_loose.append(v_url)
                                dl_res = subprocess.run(dl_cmd_loose, capture_output=True, text=True, timeout=45)

                            if dl_res.returncode == 0 and self.is_valid_video_file(v_target):
                                logger.info(f"Downloaded review video via yt-dlp search: {v_target} ({os.path.getsize(v_target)} bytes)")
                                downloaded_videos.append(v_target)
                                if len(downloaded_videos) >= max_results:
                                    break
                if downloaded_videos:
                    break
        except Exception as yte:
            logger.warning(f"yt-dlp search error: {yte}")

        if downloaded_videos:
            return {"type": "video", "files": downloaded_videos, "source": "ytdlp_search"}

        # Fallback to authentic high-resolution product photos from Shopee CDN via Bing Image Search
        logger.info(f"Video clips unavailable for '{clean_kw}'. Sourcing authentic product photos from Shopee...")
        real_images = self.search_and_download_product_images(clean_kw, item_id="viral_search", max_count=5)
        if real_images:
            return {"type": "images", "files": real_images, "source": "product_photos_search"}

        return {
            "type": "error",
            "message": f"Không tìm thấy video review phù hợp cho từ khóa '{clean_kw}'. Bạn hãy gửi link video review TikTok/Douyin hoặc gửi thẳng file video nhé!"
        }

if __name__ == "__main__":
    fetcher = MediaFetcher()
    test_prod = {
        "itemId": "test_sample",
        "productName": "Sản phẩm test",
        "imageUrls": [
            "https://images.unsplash.com/photo-1585515320310-259814833e62?w=800"
        ]
    }
    res = fetcher.fetch_media_for_product(test_prod)
    print("\n[FETCH RESULT]:", res)
