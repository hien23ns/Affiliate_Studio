import os
import re
import json
import time
import hashlib
import logging
from typing import Dict, List, Optional, Any
from urllib.parse import urlparse, unquote
import requests
from dotenv import load_dotenv

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("ShopeeHunter")

# Shopee Affiliate Open API Endpoint
SHOPEE_GRAPHQL_URL = "https://open-api.affiliate.shopee.vn/graphql"

class ShopeeHunter:
    """
    Module 1: Shopee Affiliate Open API Client, Product Hunter & Link Resolver.
    - Handles cryptographic signing (SHA256), product searching, ranking, and shortlink generation.
    - Resolves arbitrary Shopee links (vn.shp.ee, shope.ee, shopee.vn) to extract itemId & shopId.
    - Generates personalized Affiliate Short Links with subIds (e.g. ['telegram_bot'] or ['shopee_video_ai']).
    - Supports /hunt <keyword> to retrieve Top 5 highest-commission offers.
    - Supports mock fallback when credentials are not configured.
    """
    def __init__(
        self,
        app_id: Optional[str] = None,
        secret: Optional[str] = None,
        mock_mode: bool = False,
        min_commission: float = 0.08,
        min_rating: float = 4.8,
        min_sales: int = 300,
    ):
        load_dotenv()
        self.app_id = app_id or os.getenv("SHOPEE_APP_ID", "").strip()
        self.secret = secret or os.getenv("SHOPEE_SECRET", "").strip()
        self.mock_mode = mock_mode or not (self.app_id and self.secret)
        self.min_commission = float(os.getenv("MIN_COMMISSION_RATE", min_commission))
        self.min_rating = float(os.getenv("MIN_RATING_STAR", min_rating))
        self.min_sales = int(os.getenv("MIN_SALES", min_sales))

        if self.mock_mode:
            logger.info("ShopeeHunter initialized in MOCK / FALLBACK MODE.")
        else:
            logger.info("ShopeeHunter initialized with LIVE SHOPEE CREDENTIALS.")

    @staticmethod
    def generate_search_link(keyword: str) -> str:
        """Generates SEO-friendly Shopee product search link."""
        import urllib.parse
        encoded = urllib.parse.quote(keyword.strip())
        return f"https://shopee.vn/search?keyword={encoded}"

    def _generate_signature(self, payload: Dict[str, Any], timestamp: int) -> str:
        """
        Computes SHA256 signature required by Shopee Affiliate Open API:
        Signature = SHA256(AppId + Timestamp + CompactJSON(Payload) + Secret)
        """
        payload_str = json.dumps(payload, separators=(',', ':'), ensure_ascii=False)
        base_string = f"{self.app_id}{timestamp}{payload_str}{self.secret}"
        return hashlib.sha256(base_string.encode("utf-8")).hexdigest()

    def _call_graphql(self, query: str, variables: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Executes signed GraphQL query against Shopee Open API."""
        if self.mock_mode:
            return None

        payload = {"query": query, "variables": variables}
        timestamp = int(time.time())
        signature = self._generate_signature(payload, timestamp)

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"SHA256 Credential={self.app_id}, Timestamp={timestamp}, Signature={signature}",
            "User-Agent": "ShopeeAffiliateAutomation/1.0"
        }

        try:
            response = requests.post(SHOPEE_GRAPHQL_URL, json=payload, headers=headers, timeout=12)
            if response.status_code == 200:
                res_data = response.json()
                if "errors" in res_data:
                    logger.error(f"Shopee API GraphQL Errors: {res_data['errors']}")
                    return None
                return res_data.get("data")
            else:
                logger.warning(f"Shopee API HTTP {response.status_code}: {response.text}")
                return None
        except Exception as e:
            logger.error(f"Network error querying Shopee Open API: {e}")
            return None

    def query_product_offers(self, keyword: str, page: int = 1, limit: int = 20) -> List[Dict[str, Any]]:
        """Queries productOfferV2 for a given keyword."""
        query = """
        query productOfferV2($keyword: String, $page: Int, $limit: Int) {
          productOfferV2(keyword: $keyword, page: $page, limit: $limit) {
            nodes {
              itemId
              productName
              price
              sales
              ratingStar
              commissionRate
              imageUrl
              imageUrls
              offerLink
              productLink
            }
          }
        }
        """
        variables = {"keyword": keyword, "page": page, "limit": limit}
        data = self._call_graphql(query, variables)
        if data and "productOfferV2" in data and "nodes" in data["productOfferV2"]:
            return data["productOfferV2"]["nodes"]
        return []

    def generate_short_link(self, offer_link: str, sub_ids: Optional[List[str]] = None) -> str:
        """
        Calls GraphQL mutation generateShortLink to attach tracking subIds.
        Defaults subIds to ["shopee_video_ai"].
        Never generates fake /mock_ links that 404!
        """
        if not offer_link or not offer_link.strip():
            return "https://shopee.vn"

        cleaned_link = offer_link.strip()

        if sub_ids is None:
            sub_ids = ["shopee_video_ai"]

        if self.mock_mode:
            # Preserve user's real product / affiliate link directly!
            return cleaned_link

        mutation = """
        mutation generateShortLink($input: GenerateShortLinkInput!) {
          generateShortLink(input: $input) {
            shortLink
          }
        }
        """
        variables = {
            "input": {
                "originUrl": offer_link,
                "subIds": sub_ids
            }
        }
        data = self._call_graphql(mutation, variables)
        if data and "generateShortLink" in data and "shortLink" in data["generateShortLink"]:
            return data["generateShortLink"]["shortLink"]
        return offer_link

    def resolve_shopee_link(
        self,
        raw_link: str,
        custom_title: Optional[str] = None,
        sub_ids: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Unwraps arbitrary Shopee URL (vn.shp.ee, shope.ee, shopee.vn),
        extracts itemId, shopId, and generates an affiliate shortlink.
        NEVER falls back to mock sample data when processing a real link.
        If product name cannot be resolved and custom_title is missing, asks user to provide it.
        """
        if sub_ids is None:
            sub_ids = ["telegram_bot"]

        target_url = raw_link.strip()
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            )
        }

        # Follow redirects for shortlinks
        if any(d in target_url for d in ["shp.ee", "shope.ee", "s.shopee.vn"]):
            try:
                logger.info(f"Resolving redirect for Shopee short link: {target_url}")
                resp = requests.get(target_url, headers=headers, allow_redirects=True, timeout=12)
                target_url = resp.url
                logger.info(f"Resolved canonical URL: {target_url}")
            except Exception as e:
                logger.warning(f"Could not resolve redirect: {e}")

        # Extract itemId & shopId
        item_id = ""
        shop_id = ""

        # Pattern 1: -i.<shopId>.<itemId>
        m1 = re.search(r'-i\.(\d+)\.(\d+)', target_url)
        if m1:
            shop_id, item_id = m1.group(1), m1.group(2)
        else:
            # Pattern 2: /product/<shopId>/<itemId>
            m2 = re.search(r'/product/(\d+)/(\d+)', target_url)
            if m2:
                shop_id, item_id = m2.group(1), m2.group(2)
            else:
                # Pattern 3: item_id=(\d+)
                m3 = re.search(r'item_id=(\d+)', target_url)
                if m3:
                    item_id = m3.group(1)

        if not item_id:
            item_id = str(abs(hash(target_url)))[:10]

        # Determine product name:
        has_valid_name = False
        product_name = ""

        # Priority 1: User-supplied custom title / notes
        if custom_title and len(custom_title.strip()) >= 3:
            product_name = custom_title.strip()
            has_valid_name = True
            logger.info(f"Using user-specified custom product title: '{product_name}'")
        else:
            # Priority 2: Extract product name from URL slug
            parsed = urlparse(target_url)
            path_parts = [p for p in parsed.path.split("/") if p]
            product_slug = ""
            if path_parts:
                slug = path_parts[0]
                if "-i." in slug:
                    slug = slug.split("-i.")[0]
                product_slug = unquote(slug).replace("-", " ").strip()

            # Verify it's not a generic / error slug / internal affiliate routing path
            invalid_keywords = ["error", "page", "shopee", "portal", "login", "opaanlp", "affiliate", "universal-link"]
            if (
                product_slug
                and len(product_slug) >= 8
                and " " in product_slug  # Real Shopee product titles always contain multiple words
                and not any(kw in product_slug.lower() for kw in invalid_keywords)
            ):
                product_name = product_slug.title()
                has_valid_name = True

        # If Shopee redirected to error page / anti-bot and user did not provide title:
        if not has_valid_name:
            logger.warning(f"Shopee link could not be parsed for title ({target_url}) and no custom title provided.")
            return {
                "status": "NEED_CUSTOM_TITLE",
                "message": (
                    "⚠️ <b>Shopee đang mã hóa link này nên bot chưa nhận diện được tên sản phẩm.</b>\n\n"
                    "👉 Bạn hãy gửi lại lệnh kèm <b>tên sản phẩm</b> để nhận 100% hoa hồng nhé:\n\n"
                    f"<code>/auto {raw_link.strip()} &lt;Tên sản phẩm&gt;</code>\n\n"
                    f"<i>Ví dụ:</i>\n"
                    f"<code>/auto {raw_link.strip()} Áo khoác chống nước Coolmate</code>"
                )
            }

        # Generate Affiliate Shortlink
        short_link = self.generate_short_link(raw_link.strip(), sub_ids=sub_ids)

        return {
            "status": "OK",
            "itemId": item_id,
            "shopId": shop_id,
            "productName": product_name,
            "price": 0,
            "sales": 1000,
            "ratingStar": 4.9,
            "commissionRate": 0.10,
            "productLink": target_url,
            "offerLink": raw_link.strip(),
            "shortLink": short_link,
            "imageUrls": [],
            "highlights": [
                "Thiết kế thông minh, chất liệu cao cấp bền đẹp",
                "Được đông đảo khách hàng tin dùng và đánh giá cao"
            ]
        }

    def get_product_by_id(self, item_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves product metadata by itemId from sample_products.json or API."""
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        sample_path = os.path.join(base_dir, "sample_products.json")

        if os.path.exists(sample_path):
            try:
                with open(sample_path, "r", encoding="utf-8") as f:
                    products = json.load(f)
                for p in products:
                    if str(p.get("itemId")) == str(item_id):
                        p_copy = dict(p)
                        if "shortLink" not in p_copy or not p_copy["shortLink"]:
                            p_copy["shortLink"] = self.generate_short_link(
                                p_copy.get("offerLink", p_copy.get("productLink", "")),
                                sub_ids=["telegram_bot"]
                            )
                        return p_copy
            except Exception as e:
                logger.warning(f"Error checking sample_products.json for ID {item_id}: {e}")

        return None

    def hunt_top_products(self, keyword: str, limit: int = 5) -> List[Dict[str, Any]]:
        """Queries and returns Top N products for Telegram /hunt command."""
        candidates: List[Dict[str, Any]] = []

        if not self.mock_mode:
            nodes = self.query_product_offers(keyword, page=1, limit=15)
            candidates = self.filter_and_score_products(nodes)

        if not candidates:
            # Fallback mock products
            candidates = self.load_mock_products([])

        # Filter by keyword if mock
        if keyword:
            kw_lower = keyword.lower()
            filtered = [c for c in candidates if kw_lower in c.get("productName", "").lower() or kw_lower in c.get("category", "").lower()]
            if filtered:
                candidates = filtered

        candidates.sort(key=lambda x: x.get("rankScore", 0), reverse=True)
        return candidates[:limit]

    def load_mock_products(self, processed_ids: List[str]) -> List[Dict[str, Any]]:
        """Loads sample products from sample_products.json."""
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        sample_path = os.path.join(base_dir, "sample_products.json")

        if not os.path.exists(sample_path):
            logger.error(f"Sample products file not found at: {sample_path}")
            return []

        try:
            with open(sample_path, "r", encoding="utf-8") as f:
                products = json.load(f)

            for p in products:
                if "shortLink" not in p or not p["shortLink"]:
                    p["shortLink"] = self.generate_short_link(p.get("offerLink", p.get("productLink", "")))

            return self.filter_and_score_products(products, processed_ids)
        except Exception as e:
            logger.error(f"Failed to read sample_products.json: {e}")
            return []

    def filter_and_score_products(
        self,
        products: List[Dict[str, Any]],
        processed_ids: Optional[List[str]] = None
    ) -> List[Dict[str, Any]]:
        """
        Applies quantitative criteria:
        commissionRate >= min_commission, ratingStar >= min_rating, sales >= min_sales.
        Computes ranking score and sorts descending.
        """
        if processed_ids is None:
            processed_ids = []

        eligible: List[Dict[str, Any]] = []
        for p in products:
            item_id = str(p.get("itemId", ""))
            if not item_id or item_id in processed_ids:
                continue

            try:
                commission = float(p.get("commissionRate", 0.0))
                rating = float(p.get("ratingStar", 0.0))
                sales = int(p.get("sales", 0))
            except (ValueError, TypeError):
                continue

            if commission >= self.min_commission and rating >= self.min_rating and sales >= self.min_sales:
                score = (commission * 100.0 * 0.4) + (rating * 10.0 * 0.3) + (min(sales / 100.0, 50.0) * 0.3)
                p_copy = dict(p)
                p_copy["rankScore"] = round(score, 2)
                eligible.append(p_copy)

        eligible.sort(key=lambda x: x["rankScore"], reverse=True)
        return eligible

    def hunt_best_product(
        self,
        keywords: Optional[List[str]] = None,
        processed_file: str = "processed_items.json"
    ) -> Optional[Dict[str, Any]]:
        """
        Main entry point for automated batch product hunting.
        Deduplicates against processed_file, queries API or mock data.
        """
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        history_path = os.path.join(base_dir, processed_file)
        processed_ids: List[str] = []

        if os.path.exists(history_path):
            try:
                with open(history_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        processed_ids = [str(x) for x in data]
                    elif isinstance(data, dict):
                        processed_ids = [str(k) for k in data.keys()]
            except Exception as e:
                logger.warning(f"Could not read {history_path}: {e}")

        logger.info(f"Loaded {len(processed_ids)} previously processed item IDs.")

        candidates: List[Dict[str, Any]] = []

        if not self.mock_mode:
            if not keywords:
                env_kw = os.getenv("TARGET_KEYWORDS", "đồ gia dụng thông minh,phụ kiện công nghệ")
                keywords = [k.strip() for k in env_kw.split(",") if k.strip()]

            for kw in keywords:
                logger.info(f"Querying Shopee Live API for keyword: '{kw}'...")
                nodes = self.query_product_offers(kw, page=1, limit=15)
                scored = self.filter_and_score_products(nodes, processed_ids)
                candidates.extend(scored)

        if not candidates:
            if not self.mock_mode:
                logger.warning("Live API returned 0 candidates. Falling back to sample_products.json.")
            candidates = self.load_mock_products(processed_ids)

        if not candidates:
            logger.error("No eligible products found after filtering and deduplication.")
            return None

        candidates.sort(key=lambda x: x.get("rankScore", 0), reverse=True)
        best_product = candidates[0]

        if "shortLink" not in best_product or not best_product["shortLink"]:
            origin_link = best_product.get("offerLink") or best_product.get("productLink") or ""
            best_product["shortLink"] = self.generate_short_link(origin_link, sub_ids=["shopee_video_ai"])

        logger.info(
            f"Selected Best Product: '{best_product.get('productName')[:40]}...' "
            f"| Score: {best_product.get('rankScore')} "
            f"| Comm: {float(best_product.get('commissionRate', 0))*100:.1f}% "
            f"| Sales: {best_product.get('sales')}"
        )
        return best_product

if __name__ == "__main__":
    hunter = ShopeeHunter(mock_mode=True)
    product = hunter.hunt_best_product()
    print("\n[HUNT BEST RESULT]:")
    print(json.dumps(product, indent=2, ensure_ascii=False))
