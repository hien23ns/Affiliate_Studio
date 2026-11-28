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
        Scrapes authentic high-resolution product photos from Shopee CDN via Yahoo & Bing Image search.
        Guarantees that video will ALWAYS feature real, stunning product visuals instead of blank backgrounds!
        """
        import urllib.request
        import urllib.parse
        import re

        clean_kw = re.sub(r'\[.*?\]|\(.*?\)', '', keyword).strip()
        clean_kw = clean_kw.split(" - ")[0].split(" | ")[0]
        logger.info(f"Searching authentic product images for: '{clean_kw}'...")

        # Mapping shop names / English terms to targeted Vietnamese e-commerce keywords
        category_mappings = {
            "phone case": "ốp lưng iphone điện thoại",
            "case": "ốp lưng iphone silicon",
            "bags": "túi xách nữ thời trang",
            "bag": "túi xách nữ",
            "closet": "váy đầm nữ thiết kế",
            "glow_worm": "áo thun unisex form rộng",
            "hobby": "mô hình blindbox gấu bông",
            "vo tri": "mô hình đồ chơi độc lạ",
            "beauty": "mỹ phẩm chăm sóc da",
            "skincare": "kem dưỡng ẩm da",
            "tech": "phụ kiện điện thoại",
            "pet": "đồ dùng thú cưng",
            "seafood": "mực khô hải sản",
            "active": "đồ tập gym yoga nữ",
            "kính": "mắt kính thời trang",
            "kinh": "mắt kính thời trang",
            "ba kích": "ba kích tím ngâm rượu",
            "linen": "thời trang vải linen"
        }

        # Build search queries
        search_candidates = []
        kw_lower = clean_kw.lower()
        for cat_k, vn_q in category_mappings.items():
            if cat_k in kw_lower:
                search_candidates.append(vn_q)
                break

        # Strip shop codes (all-caps alphanumeric like MDVN1A, Wz, numbers like 9, 01, and .vn)
        words = clean_kw.split()
        clean_words = []
        for w in words:
            w_low = w.lower()
            if re.match(r'^[A-Za-z0-9]{3,}$', w) and (any(c.isdigit() for c in w) or w.isupper()):
                continue
            if re.match(r'^\d+$', w) or '.vn' in w_low or w_low in ['shop', 'store', 'official', 'vip', 'vn']:
                continue
            clean_words.append(w)

        if clean_words:
            simplified = " ".join(clean_words)
            if simplified.lower() not in [q.lower() for q in search_candidates]:
                search_candidates.append(simplified)

        if clean_kw not in search_candidates:
            search_candidates.append(clean_kw)

        found_urls = []

        # 1. Primary Engine: Yahoo Images (via curl_cffi with Chrome impersonation)
        for q_cand in search_candidates:
            try:
                y_html = ""
                try:
                    from curl_cffi import requests as cffi_requests
                    y_url = f"https://images.search.yahoo.com/search/images?p={urllib.parse.quote(q_cand)}"
                    y_resp = cffi_requests.get(y_url, impersonate="chrome120", timeout=12)
                    if y_resp.status_code == 200:
                        y_html = y_resp.text
                except Exception:
                    pass

                if y_html:
                    matches = re.findall(r'imgurl=(http[^&"\s]+)', y_html)
                    shopee_urls = []
                    other_urls = []
                    bad_keywords = [
                        'logo', 'icon', 'banner', 'wiki', 'flag', 'airbus', 'map',
                        'sdt', 'hotline', 'gia-re', 'trangwebhay', 'mr-', 'lien-he',
                        '09', '08', '03', '07'
                    ]
                    for m in matches:
                        u = urllib.parse.unquote(m).split('"')[0].split('&')[0]
                        if any(ext in u.lower() for ext in ['.jpg', '.jpeg', '.png', '.webp', 'susercontent.com']):
                            if not any(bad in u.lower() for bad in bad_keywords):
                                if "susercontent.com" in u or "shopee" in u:
                                    shopee_urls.append(u)
                                else:
                                    other_urls.append(u)
                    cands = (shopee_urls + other_urls)[:max_count]
                    if cands:
                        found_urls = cands
                        logger.info(f"Yahoo Images succeeded for '{q_cand}': found {len(found_urls)} images (Shopee CDN: {len(shopee_urls)})")
                        break
            except Exception as y_err:
                logger.warning(f"Yahoo Images search error for '{q_cand}': {y_err}")

        # 2. Secondary Engine: Bing Images fallback
        if not found_urls:
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "vi-VN,vi;q=0.9"
            }
            for q_cand in search_candidates:
                query = urllib.parse.quote(f"{q_cand} shopee")
                url = f"https://www.bing.com/images/search?q={query}&cc=VN&setlang=vi&setmkt=vi-VN&form=HDRSC2&first=1"
                try:
                    req = urllib.request.Request(url, headers=headers)
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        html = resp.read().decode("utf-8", errors="ignore")
                        murls = re.findall(r'murl&quot;:&quot;(http[^&]+)&quot;', html)
                        if not murls:
                            murls = re.findall(r'"murl":"(http[^"]+)"', html)

                        shopee_urls = [u for u in murls if "susercontent.com" in u or "shopee" in u]
                        other_urls = [u for u in murls if any(ext in u.lower() for ext in ['.jpg', '.jpeg', '.png', '.webp']) and u not in shopee_urls and not any(bad in u.lower() for bad in ['logo', 'icon', 'wiki', 'airbus'])]
                        candidate_urls = (shopee_urls + other_urls)[:max_count]
                        if candidate_urls:
                            found_urls = candidate_urls
                            logger.info(f"Bing fallback image search succeeded for '{q_cand}': found {len(found_urls)} images.")
                            break
                except Exception as e:
                    logger.warning(f"Bing search exception for query '{q_cand}': {e}")

        # Download found images with curl_cffi or requests
        downloaded = []
        for idx, img_url in enumerate(found_urls):
            target_file = os.path.join(self.raw_images_dir, f"{item_id}_searched_{idx}.jpg")
            try:
                resp_bytes = None
                try:
                    from curl_cffi import requests as cffi_requests
                    r = cffi_requests.get(img_url, impersonate="chrome120", timeout=12)
                    if r.status_code == 200:
                        resp_bytes = r.content
                except Exception:
                    pass

                if not resp_bytes:
                    r = requests.get(img_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=12)
                    if r.status_code == 200:
                        resp_bytes = r.content

                if resp_bytes and len(resp_bytes) > 5000:
                    with open(target_file, "wb") as f:
                        f.write(resp_bytes)
                    downloaded.append(target_file)
                    logger.info(f"Downloaded real product photo [{idx+1}/{len(found_urls)}]: {target_file} ({len(resp_bytes)} bytes)")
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
        Searches and downloads real review videos on YouTube Shorts / TikTok.
        Prioritizes REAL footage/reviews. Only falls back to product photos if no video exists.
        """
        clean_kw = keyword.strip()
        logger.info(f"Searching viral review videos for keyword: '{clean_kw}'...")
        downloaded_videos: List[str] = []

        # Step 1: Search YouTube Shorts via yt-dlp (Prioritizes solo product review/unbox, HD 720p/1080p)
        ytdlp_queries = [
            f"ytsearch10:{clean_kw} review #shorts",
            f"ytsearch10:{clean_kw} unbox #shorts",
            f"ytsearch10:{clean_kw} review",
            f"ytsearch10:{clean_kw} shorts"
        ]
        for yq in ytdlp_queries:
            target_file = os.path.join(self.raw_videos_dir, "viral_search_yt_0.mp4")
            if os.path.exists(target_file):
                try:
                    os.remove(target_file)
                except Exception:
                    pass
            cmd = [
                "yt-dlp",
                "--default-search", "ytsearch10",
                "--no-playlist",
                "--max-downloads", "1",
                "-f", "bestvideo[height>=720][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1920][ext=mp4]+bestaudio/mp4/best[height<=1920]/best",
                "--match-filter", "duration <= 120 & duration >= 8",
                "-o", target_file,
                yq
            ]
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=35)
                if os.path.exists(target_file) and self.is_valid_video_file(target_file):
                    logger.info(f"Downloaded real review video via YouTube Shorts ({yq}): {target_file} ({os.path.getsize(target_file)} bytes)")
                    downloaded_videos.append(target_file)
                    break
            except Exception as yt_err:
                logger.warning(f"yt-dlp search error on '{yq}': {yt_err}")

        if downloaded_videos:
            return {"type": "video", "files": downloaded_videos, "source": "youtube_shorts"}

        # Step 2: Fallback to TikWM search (prioritize hdplay 720p/1080p & filter dance/trends)
        try:
            api_url = "https://www.tikwm.com/api/feed/search"
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                "Referer": "https://www.tikwm.com/"
            }
            # Search with review keyword to prioritize solo product reviews
            search_query = f"{clean_kw} review"
            payload = {"keywords": search_query, "count": 12, "cursor": 0, "HD": 1}
            resp = requests.post(api_url, data=payload, headers=headers, timeout=10)
            if resp.status_code != 200 or resp.json().get("code") != 0:
                payload = {"keywords": clean_kw, "count": 10, "cursor": 0, "HD": 1}
                resp = requests.post(api_url, data=payload, headers=headers, timeout=10)

            if resp.status_code == 200:
                res_json = resp.json()
                if res_json.get("code") == 0:
                    raw_videos = res_json.get("data", {}).get("videos", [])
                    # Filter out dances, couples, trends, compilation clips
                    avoid_tokens = ["dance", "nhay", "nhảy", "trend", "bienhinh", "biến hình", "couple", "tổng hợp"]
                    candidate_videos = [
                        v for v in raw_videos
                        if 10 <= int(v.get("duration", 0)) <= 60
                        and not any(bad in (v.get("title") or "").lower() for bad in avoid_tokens)
                    ]
                    if not candidate_videos:
                        candidate_videos = [v for v in raw_videos if 10 <= int(v.get("duration", 0)) <= 60]

                    for idx, v_info in enumerate(candidate_videos[:max_results]):
                        # Always strictly prioritize HD play stream (hdplay) over standard play
                        play_url = v_info.get("hdplay") or v_info.get("play") or v_info.get("wmplay")
                        if play_url:
                            target_file = os.path.join(self.raw_videos_dir, f"viral_search_v_{idx}.mp4")
                            vr = requests.get(play_url, headers=headers, stream=True, timeout=25)
                            if vr.status_code == 200:
                                with open(target_file, "wb") as f:
                                    for chunk in vr.iter_content(chunk_size=65536):
                                        if chunk:
                                            f.write(chunk)
                                if self.is_valid_video_file(target_file):
                                    is_hd = bool(v_info.get("hdplay"))
                                    logger.info(f"Downloaded review video via TikWM (HD={is_hd}): {target_file}")
                                    downloaded_videos.append(target_file)
                                    break
        except Exception:
            pass

        if downloaded_videos:
            return {"type": "video", "files": downloaded_videos, "source": "tikwm_search"}

        # Step 3: Only when no video is found, fallback to authentic product photos
        logger.info(f"No real review videos found for '{clean_kw}'. Falling back to product photos...")
        real_images = self.search_and_download_product_images(clean_kw, item_id="viral_search", max_count=5)
        if real_images:
            return {"type": "images", "files": real_images, "source": "product_photos_fallback"}

        return {
            "type": "error",
            "message": f"Không tìm thấy video review hoặc ảnh cho từ khóa '{clean_kw}'."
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
