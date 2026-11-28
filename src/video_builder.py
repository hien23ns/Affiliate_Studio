import os
import sys
import re
import glob
import time
import random
import asyncio
import subprocess
import logging
import shutil
import tempfile
from typing import Dict, List, Optional, Any
import edge_tts

from src.script_generator import sanitize_for_tts

logger = logging.getLogger("VideoBuilder")

class VideoBuilder:
    """
    Module 4: Ultra-Lightweight Video Production Engine.
    - Zero heavy render libraries: pure FFmpeg subprocess + Edge-TTS (with gTTS fallback).
    - Cross-platform compatible (Windows & Ubuntu runner).
    - Priority 1: Video Mashup Mode.
        * Cuts downloaded Douyin/TikTok/Shopee videos into 3.5s segments.
        * Shuffles segments randomly.
        * Strips audio (-an).
        * Anti-reup transforms: hflip, scale=1.08*iw, crop to 1080x1920, setpts=0.96*PTS.
        * Loops to match exact voiceover duration.
    - Fallback: Animated Image Slideshow Mode.
        * Loops images with max 3.5s per image.
        * Alternates smooth zoom-in and zoom-out (zoompan).
    - BGM Mixing: Picks random MP3 from assets/bgm/, loops, and mixes at volume=0.12.
    - Subtitle Engine:
        * Shopee Video styled hardsub: Font Arial/Bold, Size 18, Yellow (&H0000FFFF&),
          Black outline (&H00000000&), Translucent box (&H80000000&), BorderStyle=3,
          Alignment=2, MarginV=380 (Above bottom safe zone).
        * Pure POSIX relative path execution to prevent Windows colon/backslash bugs.
    """
    def __init__(
        self,
        voice: str = "vi-VN-HoaiMyNeural",
        rate: str = "+15%",
        pitch: str = "+2Hz",
        output_dir: Optional[str] = None
    ):
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.output_dir = os.path.join(base_dir, "output") if output_dir is None else output_dir
        self.bgm_dir = os.path.join(base_dir, "assets", "bgm")
        os.makedirs(self.output_dir, exist_ok=True)
        self.voice = voice
        self.rate = rate
        self.pitch = pitch

    def select_voice_for_product(self, product: Optional[Dict[str, Any]] = None) -> str:
        """
        Auto-selects optimal neural voice by product type:
        - Tech, gaming, male apparel/grooming -> vi-VN-NamMinhNeural
        - Lifestyle, cosmetics, home, generic -> vi-VN-HoaiMyNeural
        """
        if not product:
            return self.voice

        prod_text = " ".join([
            str(product.get("productName", "")),
            str(product.get("category", "")),
            " ".join(product.get("highlights", []))
        ]).lower()

        male_keywords = [
            "nam", "đàn ông", "cạo râu", "công nghệ", "gaming", "game",
            "điện tử", "máy tính", "tai nghe", "cáp sạc", "pin dự phòng",
            "củ sạc", "loa bluetooth", "smartwatch", "đồng hồ thông minh"
        ]

        for kw in male_keywords:
            if re.search(r'\b' + re.escape(kw) + r'\b', prod_text):
                logger.info(f"Detected male/tech product keyword '{kw}'. Selecting voice: vi-VN-NamMinhNeural")
                return "vi-VN-NamMinhNeural"

        logger.info("Selecting default voice: vi-VN-HoaiMyNeural")
        return "vi-VN-HoaiMyNeural"

    async def _async_edge_tts(self, text: str, voice_path: str, raw_srt_path: str, voice: Optional[str] = None):
        """Asynchronously streams Edge-TTS audio and boundary markers with timeout protection."""
        target_voice = voice or self.voice
        communicate = edge_tts.Communicate(text, voice=target_voice, rate=self.rate, pitch=self.pitch)
        submaker = edge_tts.SubMaker()

        async def _stream_worker():
            with open(voice_path, "wb") as f:
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
                    elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                        submaker.feed(chunk)

        # 50-second timeout to allow smooth streaming of full 60-70 word scripts on residential networks
        await asyncio.wait_for(_stream_worker(), timeout=50.0)

        with open(raw_srt_path, "w", encoding="utf-8") as f:
            f.write(submaker.get_srt())

    def _fallback_gtts(self, text: str, voice_path: str, srt_path: str):
        """Ultra-reliable fallback voiceover using Google TTS when Microsoft endpoint throttles."""
        logger.info("Using gTTS as bulletproof voiceover fallback...")
        from gtts import gTTS
        tts = gTTS(text=text, lang="vi", slow=False)
        tts.save(voice_path)

        # Generate synchronized sentence timestamps for subtitles
        duration = self.get_media_duration(voice_path)
        sentences = [s.strip() for s in text.replace("!", ".").replace("?", ".").split(".") if s.strip()]
        if not sentences:
            sentences = [text]

        s_dur = duration / len(sentences)
        blocks = []
        for i, s in enumerate(sentences):
            start_s = i * s_dur
            end_s = (i + 1) * s_dur
            sh = int(start_s // 3600); sm = int((start_s % 3600) // 60); ss = int(start_s % 60); sms = int((start_s % 1) * 1000)
            eh = int(end_s // 3600); em = int((end_s % 3600) // 60); es = int(end_s % 60); ems = int((end_s % 1) * 1000)
            blocks.append(f"{i+1}\n{sh:02d}:{sm:02d}:{ss:02d},{sms:03d} --> {eh:02d}:{em:02d}:{es:02d},{ems:03d}\n{s}\n")

        with open(srt_path, "w", encoding="utf-8") as f:
            f.write("\n".join(blocks))

    def restore_display_text(self, t: str) -> str:
        """Converts phonetic TTS tokens back to elegant brand and tech spellings for onscreen subtitles."""
        t = re.sub(r'\bcun(\s*m[eéè]t)?\b', 'Coolmate', t, flags=re.IGNORECASE)
        t = re.sub(r'\bđây(\s*li\s*goe)?\b', 'Daily Wear', t, flags=re.IGNORECASE)
        t = re.sub(r'\bu\s*vê\b', 'UV', t, flags=re.IGNORECASE)
        t = re.sub(r'\btai\s*xi\b', 'Type-C', t, flags=re.IGNORECASE)
        t = re.sub(r'\blai\s*ning\b', 'Lightning', t, flags=re.IGNORECASE)
        t = re.sub(r'\bbờ\s*lu\s*tút\b', 'Bluetooth', t, flags=re.IGNORECASE)
        t = re.sub(r'\bu\s*ét\s*bi\b', 'USB', t, flags=re.IGNORECASE)
        t = re.sub(r'\blét\b', 'LED', t, flags=re.IGNORECASE)
        return t

    def _optimize_subtitles_for_mobile(self, raw_srt_path: str, clean_srt_path: str, max_words: int = 3):
        """
        Parses raw SRT and reformats into short 2-3 word chunks per display line.
        Restores proper brand capitalization and calculates proportional timestamps.
        """
        if not os.path.exists(raw_srt_path) or os.path.getsize(raw_srt_path) == 0:
            logger.warning("Raw SRT empty or missing. Creating fallback subtitle.")
            with open(clean_srt_path, "w", encoding="utf-8") as f:
                f.write("1\n00:00:00,000 --> 00:00:05,000\nXem giỏ hàng để nhận ưu đãi\n\n")
            return

        def parse_time_ms(t_str: str) -> int:
            parts = t_str.strip().replace(",", ":").split(":")
            h, m, s, ms = int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3])
            return h * 3600000 + m * 60000 + s * 1000 + ms

        def format_time_srt(ms: int) -> str:
            h = ms // 3600000
            ms %= 3600000
            m = ms // 60000
            ms %= 60000
            s = ms // 1000
            ms %= 1000
            return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

        try:
            with open(raw_srt_path, "r", encoding="utf-8") as f:
                content = f.read().strip()

            # Restore brand names across entire transcript before splitting into chunks
            content = self.restore_display_text(content)

            blocks = content.split("\n\n")
            reformatted_blocks: List[str] = []
            block_idx = 1

            for block in blocks:
                lines = [line.strip() for line in block.split("\n") if line.strip()]
                if len(lines) < 3:
                    continue

                time_line = lines[1]
                if "-->" not in time_line:
                    continue
                start_str, end_str = time_line.split("-->")
                start_ms = parse_time_ms(start_str)
                end_ms = parse_time_ms(end_str)
                total_duration = max(end_ms - start_ms, 500)

                text = " ".join(lines[2:])
                words = text.split()
                if not words:
                    continue

                # Break words into chunks of max_words (2-3 words for single-line mobile subtitles)
                word_chunks = [words[i:i + max_words] for i in range(0, len(words), max_words)]
                chunk_duration = total_duration / len(word_chunks)

                for c_i, chunk in enumerate(word_chunks):
                    c_start = int(start_ms + c_i * chunk_duration)
                    c_end = int(start_ms + (c_i + 1) * chunk_duration)
                    chunk_text = " ".join(chunk).upper()

                    reformatted_blocks.append(
                        f"{block_idx}\n{format_time_srt(c_start)} --> {format_time_srt(c_end)}\n{chunk_text}\n"
                    )
                    block_idx += 1

            with open(clean_srt_path, "w", encoding="utf-8") as f:
                f.write("\n".join(reformatted_blocks))

            logger.info(f"Reformatted subtitles into {len(reformatted_blocks)} punchy mobile lines.")
        except Exception as e:
            logger.error(f"Error optimizing subtitles: {e}. Preserving raw SRT.")
            shutil.copy(raw_srt_path, clean_srt_path)

    def generate_voice_and_subtitles(
        self,
        script_text: str,
        work_dir: str,
        product: Optional[Dict[str, Any]] = None
    ) -> Dict[str, str]:
        """Generates voice.mp3 and subs.srt with multi-tier fallback and retry."""
        voice_path = os.path.join(work_dir, "voice.mp3")
        raw_srt = os.path.join(work_dir, "raw_subs.srt")
        final_srt = os.path.join(work_dir, "subs.srt")

        clean_text = sanitize_for_tts(script_text)
        selected_voice = self.select_voice_for_product(product)
        logger.info(f"Synthesizing voiceover ({selected_voice}, rate={self.rate}, pitch={self.pitch})...")

        tts_success = False
        # Up to 3 attempts with Edge-TTS
        for attempt in range(1, 4):
            try:
                asyncio.run(self._async_edge_tts(clean_text, voice_path, raw_srt, voice=selected_voice))
                if os.path.exists(voice_path) and os.path.getsize(voice_path) > 2000:
                    tts_success = True
                    logger.info(f"Edge-TTS voiceover synthesized successfully on attempt {attempt}.")
                    break
            except Exception as e:
                logger.warning(f"Edge-TTS attempt {attempt} failed ({e}).")
                time.sleep(1)

        if not tts_success:
            logger.warning("All Edge-TTS attempts failed. Engaging instant gTTS engine.")
            self._fallback_gtts(clean_text, voice_path, raw_srt)

        self._optimize_subtitles_for_mobile(raw_srt, final_srt)
        return {"voice": voice_path, "subs": final_srt}

    def get_media_duration(self, file_path: str) -> float:
        """Retrieves exact media duration in seconds via FFprobe."""
        cmd = [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            file_path
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=True)
            return float(res.stdout.strip())
        except Exception as e:
            logger.warning(f"Could not determine duration for {file_path}: {e}")
            return 25.0

    def ensure_default_bgm(self) -> str:
        """Auto-generates assets/bgm/default_beat.mp3 using FFmpeg synthesis if no BGM exists."""
        os.makedirs(self.bgm_dir, exist_ok=True)
        default_bgm = os.path.join(self.bgm_dir, "default_beat.mp3")
        if not os.path.exists(default_bgm) or os.path.getsize(default_bgm) < 1000:
            logger.info("Generating default ambient background beat via FFmpeg...")
            cmd = [
                "ffmpeg", "-y",
                "-f", "lavfi",
                "-i", "anoisesrc=d=32:c=pink:r=44100:a=0.012,lowpass=f=350",
                "-f", "lavfi",
                "-i", "sine=frequency=261.63:r=44100",
                "-filter_complex", "[1:a]volume=0.06,tremolo=f=3:d=0.7[melody];[0:a][melody]amix=inputs=2:duration=first",
                "-t", "30",
                "-c:a", "libmp3lame",
                "-b:a", "128k",
                default_bgm
            ]
            try:
                subprocess.run(cmd, capture_output=True, check=True)
                logger.info(f"Generated default BGM successfully: {default_bgm}")
            except Exception as e:
                logger.warning(f"Could not generate default BGM: {e}")
        return default_bgm

    def get_bgm_file(self) -> Optional[str]:
        """Finds a random MP3 file in assets/bgm/, or ensures default synthetic beat exists."""
        if os.path.exists(self.bgm_dir):
            bgm_files = glob.glob(os.path.join(self.bgm_dir, "*.mp3"))
            if bgm_files:
                return random.choice(bgm_files)
        return self.ensure_default_bgm()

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

    def _build_video_mashup(self, video_files: List[str], target_duration: float, temp_dir: str) -> str:
        """
        Cuts downloaded videos into 3.0-3.5s segments, shuffles them,
        applies anti-reup transforms (hflip, scale=1.08*iw, crop to 1080x1920, setpts=0.96*PTS, -an),
        and concatenates to match target_duration.
        Normalizes any input codec (H.265/HEVC, variable FPS) to standard 30fps H.264.
        """
        # Filter for files that actually have video streams
        valid_vids = [v for v in video_files if self.is_valid_video_file(v)]
        if not valid_vids:
            logger.warning("No video files containing valid video streams found for mashup.")
            raise RuntimeError("No valid video streams available.")

        logger.info(f"Assembling Video Mashup from {len(valid_vids)} valid video stream(s)...")
        all_segments: List[str] = []
        seg_idx = 0

        for v_i, v_path in enumerate(valid_vids):
            v_dur = self.get_media_duration(v_path)
            logger.info(f"Source video [{v_i+1}/{len(valid_vids)}]: {v_path} (duration: {v_dur:.2f}s)")

            if v_dur <= 0.5:
                continue

            # Slicing strategy:
            # Slices are 3.8s - 4.5s (default 4.0s) for calm, professional, high-retention pacing
            # Preserves natural chronological storytelling (unboxing -> features -> hands-on demo)
            if v_dur <= 4.0:
                slice_configs = [(0.0, v_dur)]
            else:
                seg_len = 4.0
                num_slices = max(1, int(v_dur // seg_len))
                slice_configs = [(s_i * seg_len, seg_len) for s_i in range(num_slices)]

            for start_time, duration in slice_configs:
                seg_out = os.path.join(temp_dir, f"raw_seg_{seg_idx}.mp4")

                # Anti-reup filter:
                # 1. scale & crop with 1.12x subtle zoom to 1080x1920 9:16
                # 2. NO hflip: keep product logos and brand text authentic and readable
                # 3. subtle color grade: eq=contrast=1.05:saturation=1.08
                # 4. enforce uniform fps=30 (fixes variable frame rates from TikTok/Douyin)
                # 5. setpts=PTS/1.04 for subtle speed variation (1.04x)
                vf = (
                    "scale=1080*1.12:1920*1.12:force_original_aspect_ratio=increase,"
                    "crop=1080:1920,"
                    "setsar=1,"
                    "eq=contrast=1.05:saturation=1.08,"
                    "fps=30,"
                    "setpts=PTS/1.04"
                )

                cmd = [
                    "ffmpeg", "-y",
                    "-ss", f"{start_time:.2f}",
                    "-i", v_path,
                    "-t", f"{duration:.2f}",
                    "-vf", vf,
                    "-c:v", "libx264",
                    "-preset", "veryfast",
                    "-pix_fmt", "yuv420p",
                    "-r", "30",
                    "-an",
                    seg_out
                ]
                try:
                    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                    if res.returncode == 0 and os.path.exists(seg_out) and os.path.getsize(seg_out) > 5000:
                        all_segments.append(seg_out)
                        seg_idx += 1
                    else:
                        logger.warning(f"FFmpeg slice failed for {v_path} (returncode {res.returncode}): {res.stderr[:200]}")
                except Exception as e:
                    logger.warning(f"Failed cutting segment from {v_path}: {e}")

        if not all_segments:
            raise RuntimeError("Could not produce any valid video segments for mashup.")

        # Keep natural chronological order for 100% product & story consistency (NO random shuffle)
        # Loop segments sequentially if total duration is less than target duration
        mashup_list: List[str] = []
        accumulated_duration = 0.0
        while accumulated_duration < target_duration + 2.0:
            for s in all_segments:
                mashup_list.append(s)
                accumulated_duration += 4.0
                if accumulated_duration >= target_duration + 2.0:
                    break

        concat_list_file = os.path.join(temp_dir, "video_concat.txt")
        with open(concat_list_file, "w", encoding="utf-8") as f:
            for seg in mashup_list:
                f.write(f"file '{seg.replace(os.sep, '/')}'\n")

        visual_mp4 = os.path.join(temp_dir, "visual_base.mp4")
        cmd_concat = [
            "ffmpeg", "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", concat_list_file,
            "-t", f"{target_duration:.2f}",
            "-c", "copy",
            visual_mp4
        ]
        subprocess.run(cmd_concat, check=True, capture_output=True)
        logger.info(f"Video mashup successfully assembled: {visual_mp4}")
        return visual_mp4

    def _build_slideshow(self, image_files: List[str], target_duration: float, temp_dir: str) -> str:
        """
        Creates smooth Ken Burns slideshow from images:
        - Image duration capped at 3.5s per slide (never static > 4s).
        - Loops images circularly until target_duration is fulfilled.
        - Alternates smooth zoom-in and zoom-out.
        """
        logger.info(f"Creating dynamic slideshow from {len(image_files)} images...")
        slide_duration = 3.5
        needed_slides = int(target_duration // slide_duration) + 1

        # Circular loop of images
        slides_to_render = [image_files[i % len(image_files)] for i in range(needed_slides)]
        slide_segments: List[str] = []

        for s_i, img_path in enumerate(slides_to_render):
            seg_out = os.path.join(temp_dir, f"slide_{s_i}.mp4")
            
            # Ensure input slide file exists and has content
            if not os.path.exists(img_path) or os.path.getsize(img_path) < 100:
                logger.warning(f"Slide image {img_path} missing or empty. Regenerating background frame...")
                subprocess.run([
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x1A1A24:s=1080x1920:d=1",
                    "-frames:v", "1", img_path
                ], capture_output=True, timeout=10)

            # Alternating zoom-in and zoom-out
            zoom_expr = "min(zoom+0.0015,1.15)" if (s_i % 2 == 0) else "max(1.15-0.0015*on,1.0)"
            pan_expr = "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            frames_count = int(slide_duration * 30) + 15

            vf_zoom = (
                f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"zoompan=z='{zoom_expr}':{pan_expr}:d={frames_count}:s=1080x1920:fps=30"
            )

            cmd_slide = [
                "ffmpeg", "-y",
                "-loop", "1",
                "-i", img_path,
                "-vf", vf_zoom,
                "-t", f"{slide_duration:.2f}",
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-pix_fmt", "yuv420p",
                "-an", seg_out
            ]
            try:
                res_s = subprocess.run(cmd_slide, capture_output=True, text=True, timeout=25)
                if res_s.returncode != 0 or not os.path.exists(seg_out):
                    logger.warning(f"Zoompan slide failed (returncode {res_s.returncode}). Using safe static scale fallback.")
                    cmd_simple = [
                        "ffmpeg", "-y",
                        "-loop", "1",
                        "-i", img_path,
                        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
                        "-t", f"{slide_duration:.2f}",
                        "-c:v", "libx264",
                        "-preset", "veryfast",
                        "-pix_fmt", "yuv420p",
                        "-an", seg_out
                    ]
                    subprocess.run(cmd_simple, check=True, capture_output=True, timeout=20)
                slide_segments.append(seg_out)
            except Exception as slide_err:
                logger.error(f"Error producing slide segment {s_i}: {slide_err}")

        concat_list = os.path.join(temp_dir, "slide_concat.txt")
        with open(concat_list, "w", encoding="utf-8") as f:
            for s in slide_segments:
                f.write(f"file '{s.replace(os.sep, '/')}'\n")

        visual_mp4 = os.path.join(temp_dir, "visual_base.mp4")
        cmd_concat = [
            "ffmpeg", "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", concat_list,
            "-t", f"{target_duration:.2f}",
            "-c", "copy",
            visual_mp4
        ]
        subprocess.run(cmd_concat, check=True, capture_output=True)
        return visual_mp4

    def build_video(
        self,
        product: Dict[str, Any],
        script_text: str,
        media_info: Dict[str, Any]
    ) -> str:
        """
        Orchestrates full FFmpeg render:
        1. Synthesizes voice & subtitles in isolated temp directory.
        2. Builds 9:16 Visual Stream (Video Mashup or Dynamic Slideshow).
        3. Mixes background music (BGM @ 12% vol).
        4. Burns styled Shopee Video hardsubs in upper safe zone (MarginV=380).
        """
        item_id = str(product.get("itemId", "shopee_video"))
        final_output = os.path.join(self.output_dir, f"shopee_{item_id}.mp4")

        with tempfile.TemporaryDirectory() as temp_dir:
            logger.info(f"Working in isolated render directory: {temp_dir}")

            # Step 1: Voice & Subtitles
            voice_script_str = script_text.get("voice_script", "") if isinstance(script_text, dict) else str(script_text)
            tts_res = self.generate_voice_and_subtitles(voice_script_str, temp_dir, product=product)
            voice_file = tts_res["voice"]
            srt_file = tts_res["subs"]
            voice_duration = self.get_media_duration(voice_file)
            target_duration = round(voice_duration / 1.04, 2)
            logger.info(f"Target video duration: {target_duration}s (voice: {voice_duration}s @ 1.04x speed)")

            # Step 2: Prepare Visual Stream (Mashup vs Slideshow)
            media_type = media_info.get("type", "images")
            media_files = media_info.get("files", [])

            visual_mp4 = None
            if media_type == "video" and media_files:
                try:
                    visual_mp4 = self._build_video_mashup(media_files, target_duration, temp_dir)
                except Exception as e:
                    logger.warning(f"Video mashup assembly failed ({e}). Falling back to dynamic slideshow...")

            if not visual_mp4:
                # Fallback to image slideshow
                image_files = [f for f in media_files if f.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))]
                if not image_files:
                    from src.media_fetcher import MediaFetcher
                    fetcher = MediaFetcher()
                    image_files = fetcher.download_product_images(product)
                if not image_files:
                    from src.media_fetcher import MediaFetcher
                    fetcher = MediaFetcher()
                    image_files = fetcher.generate_fallback_slide_images(product, count=3)
                visual_mp4 = self._build_slideshow(image_files, target_duration, temp_dir)

            # Step 3: Audio Mixing & Anti-Reup Composition & Subtitle Burning
            bgm_file = self.get_bgm_file()

            # Copy srt locally into temp_dir if not already there
            local_srt = "subs.srt"
            dest_srt = os.path.join(temp_dir, local_srt)
            if os.path.abspath(srt_file) != os.path.abspath(dest_srt):
                shutil.copy(srt_file, dest_srt)

            # Sleek Top Badge & Translucent Cinema Tint (Never block faces or product)
            if os.path.exists("C:/Windows/Fonts/arialbd.ttf"):
                font_param = "fontfile='C\\:/Windows/Fonts/arialbd.ttf':"
            elif os.path.exists("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
                font_param = "fontfile='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf':"
            else:
                font_param = ""

            header_box = (
                "drawbox=y=85:x=(iw-360)/2:w=360:h=42:color=black@0.65:t=fill,"
                f"drawtext=text='DEAL HOT SHOPEE':{font_param}fontsize=22:fontcolor=yellow:x=(w-text_w)/2:y=96"
            )
            # Soft translucent lower-third tint (40% opacity, 210px height) - video remains visible, no harsh black voids!
            lower_ribbon = "drawbox=y=1460:x=0:w=iw:h=210:color=black@0.40:t=fill"

            # CapCut-style vibrant subtitles: Arial Bold, Gold Yellow with 3.8px solid black stroke & drop shadow
            # MarginV=46: sits perfectly in the lower safe-zone above Shopee Video shopping cart
            sub_filter = (
                f"subtitles={local_srt}:force_style='"
                f"Fontname=Arial,Bold=1,FontSize=20,"
                f"PrimaryColour=&H0000FFFF&,OutlineColour=&H00000000&,"
                f"Outline=3.8,Shadow=1.8,Alignment=2,MarginV=46'"
            )

            # Anti-reup visual transform: speed 1.04x + exact even integer scale 1208x2148 + crop 1080x1920 + top badge + tint + hardsubs
            vf_final = f"setpts=PTS/1.04,scale=1208:2148,crop=1080:1920,{header_box},{lower_ribbon},{sub_filter}"

            inputs = ["-i", visual_mp4, "-i", voice_file]

            if bgm_file and os.path.exists(bgm_file):
                logger.info(f"Mixing professional background music: {bgm_file} at 10% volume.")
                inputs.extend(["-stream_loop", "-1", "-i", bgm_file])
                filter_complex = (
                    f"[0:v]{vf_final}[vout];"
                    f"[1:a]atempo=1.04,volume=1.35[voice];"
                    f"[2:a]volume=0.10[bgm];"
                    f"[voice][bgm]amix=inputs=2:duration=first:dropout_transition=0[aout]"
                )
            else:
                filter_complex = (
                    f"[0:v]{vf_final}[vout];"
                    f"[1:a]atempo=1.04,volume=1.35[aout]"
                )

            final_cmd = [
                "ffmpeg", "-y",
                *inputs,
                "-filter_complex", filter_complex,
                "-map", "[vout]",
                "-map", "[aout]",
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "26",
                "-maxrate", "2000k",
                "-bufsize", "4000k",
                "-c:a", "aac",
                "-b:a", "192k",
                "-ar", "44100",
                "-shortest",
                final_output
            ]

            logger.info("Rendering final 1080x1920 9:16 Shopee Video with FFmpeg...")
            # Execute with cwd=temp_dir so relative subtitles path works seamlessly on both Windows and Linux
            res = subprocess.run(final_cmd, cwd=temp_dir, capture_output=True, text=True)
            if res.returncode != 0:
                clean_err = res.stderr[-400:] if res.stderr else "Unknown error"
                logger.error(f"FFmpeg render error: {clean_err}")
                raise RuntimeError(f"FFmpeg failed with exit code {res.returncode}: {clean_err}")

            if not os.path.exists(final_output) or os.path.getsize(final_output) < 50000:
                raise RuntimeError("Rendered video file is missing or corrupted.")

            file_size_mb = os.path.getsize(final_output) / (1024 * 1024)
            logger.info(f"Render completed successfully! Output: {final_output} ({file_size_mb:.2f} MB)")
            return final_output

if __name__ == "__main__":
    builder = VideoBuilder()
    print("VideoBuilder initialized successfully.")
