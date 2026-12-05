import io
import logging
import re
from typing import List

import requests
from PIL import Image

logger = logging.getLogger(__name__)

WIKI_API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {
    "User-Agent": "TexnikumRejaBot/1.0 (https://t.me/One_Save_bot; education-docx-builder)",
    "Accept": "application/json",
}


def _strip_html(text: str) -> str:
    clean = re.sub(r"<[^>]+>", "", text or "")
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


def _download_jpeg_bytes(url: str) -> bytes | None:
    try:
        r = requests.get(url, headers=HEADERS, timeout=12)
        r.raise_for_status()
        img = Image.open(io.BytesIO(r.content))
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        if img.width > 1200:
            ratio = 1200 / img.width
            img = img.resize((1200, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    except Exception as e:
        logger.warning(f"Rasm yuklashda xato ({url}): {e}")
        return None


def fetch_wikimedia_images(queries: List[str], max_images: int = 3) -> list[dict]:
    """
    Wikimedia Commons API dan mavzuga mos rasmlarni (CC litsenziyali) topib yuklaydi.
    Har bir element: {'bytes': bytes, 'caption': str, 'credit': str}
    """
    images = []
    seen_titles = set()

    for query in queries:
        if len(images) >= max_images:
            break
        q = (query or "").strip()
        if not q:
            continue
        try:
            r = requests.get(
                WIKI_API,
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrnamespace": 6,
                    "gsrsearch": q,
                    "gsrlimit": 5,
                    "prop": "imageinfo",
                    "iiprop": "url|mime|extmetadata",
                    "iiurlwidth": 1000,
                    "format": "json",
                },
                headers=HEADERS,
                timeout=12,
            )
            r.raise_for_status()
            pages = r.json().get("query", {}).get("pages", {})
        except Exception as e:
            logger.warning(f"Wikimedia qidiruv xatosi ({q}): {e}")
            continue

        for page in pages.values():
            if len(images) >= max_images:
                break
            title = page.get("title", "")
            if title in seen_titles:
                continue
            info_list = page.get("imageinfo") or []
            if not info_list:
                continue
            info = info_list[0]
            mime = info.get("mime", "")
            if mime not in ("image/jpeg", "image/png"):
                continue

            img_url = info.get("thumburl") or info.get("url")
            if not img_url:
                continue

            img_bytes = _download_jpeg_bytes(img_url)
            if not img_bytes:
                continue

            meta = info.get("extmetadata") or {}
            artist = _strip_html(meta.get("Artist", {}).get("value", "")) or "Wikimedia Commons"
            if len(artist) > 60:
                artist = artist[:57] + "..."
            license_name = _strip_html(meta.get("LicenseShortName", {}).get("value", "")) or "CC"
            desc_url = info.get("descriptionurl") or img_url
            clean_title = title.replace("File:", "").rsplit(".", 1)[0].replace("_", " ")

            seen_titles.add(title)
            images.append(
                {
                    "bytes": img_bytes,
                    "caption": f"{clean_title} ({artist}, Wikimedia Commons, {license_name})",
                    "credit": f"{artist}, \"{clean_title}\", Wikimedia Commons, {license_name} ({desc_url})",
                }
            )
            break  # har bir qidiruvdan 1 ta eng mos rasm yetarli

    return images
