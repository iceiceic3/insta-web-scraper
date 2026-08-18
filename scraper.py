import csv
import io
import json
import logging
import re
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

ROBOTS_CACHE = {}


class WebScraper:
    """Scraping engine untuk website statis dan dinamis."""

    def __init__(self):
        pass

    def _create_session(self, custom_headers=None, cookies=None, proxy=None):
        """Create a new requests.Session per call (thread-safe)."""
        session = requests.Session()
        headers = dict(DEFAULT_HEADERS)
        if custom_headers:
            headers.update(custom_headers)
        session.headers.update(headers)
        if cookies:
            for k, v in cookies.items():
                session.cookies.set(k, v)
        if proxy:
            session.proxies = {"http": proxy, "https": proxy}
        return session

    def _validate_url(self, url):
        """Validate URL scheme and format."""
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False, f"Invalid scheme '{parsed.scheme}' — only http/https allowed"
        if not parsed.netloc:
            return False, "Missing hostname"
        return True, None

    def _normalize_url(self, url):
        url = url.strip()
        parsed = urlparse(url)
        if not parsed.scheme:
            url = "https://" + url
        return url

    def _clamp_wait_time(self, wait_time):
        try:
            wait_time = int(wait_time)
        except (TypeError, ValueError):
            wait_time = 3
        return max(1, min(30, wait_time))

    # ─── Shared parsing ───────────────────────────────────────────

    def _parse_html(self, soup, css_selectors=None, extract_all_text=False):
        """Shared HTML parsing logic for both static and dynamic scraping.

        Returns consistent data shape:
        {
            "title": str,
            "meta_description": str,
            "links": [{"text", "href"}],
            "images": [{"alt", "src"}],
            "headings": [{"level", "text"}],
            "items": [{"selector", "tag", "text", ...}],
            "raw_text": str | None
        }
        """
        title = ""
        if soup.title and soup.title.string:
            title = soup.title.string.strip()

        meta_desc = ""
        meta_tag = soup.find("meta", attrs={"name": "description"})
        if meta_tag:
            meta_desc = meta_tag.get("content", "")

        headings = []
        for level in range(1, 7):
            for h in soup.find_all(f"h{level}"):
                text = h.get_text(strip=True)
                if text:
                    headings.append({"level": level, "text": text})

        if extract_all_text:
            text = soup.get_text(separator="\n", strip=True)
            lines = [line for line in text.split("\n") if line.strip()]
            return {
                "title": title,
                "meta_description": meta_desc,
                "links": [],
                "images": [],
                "headings": headings,
                "items": [{"text": line} for line in lines],
                "raw_text": "\n".join(lines),
            }

        if css_selectors:
            items = []
            for selector in css_selectors:
                elements = soup.select(selector)
                for el in elements:
                    item = {
                        "selector": selector,
                        "tag": el.name,
                        "text": el.get_text(strip=True),
                    }
                    for attr in ["href", "src", "alt", "title", "class"]:
                        val = el.get(attr)
                        if val:
                            item[attr] = " ".join(val) if isinstance(val, list) else val
                    items.append(item)
            return {
                "title": title,
                "meta_description": meta_desc,
                "links": [],
                "images": [],
                "headings": headings,
                "items": items,
                "raw_text": None,
            }

        # Default: extract links + images + headings
        links = []
        for a in soup.find_all("a", href=True):
            links.append({
                "text": a.get_text(strip=True),
                "href": urljoin(soup.url if hasattr(soup, "url") else "", a["href"]),
            })

        images = []
        for img in soup.find_all("img", src=True):
            images.append({
                "alt": img.get("alt", ""),
                "src": urljoin(soup.url if hasattr(soup, "url") else "", img["src"]),
            })

        return {
            "title": title,
            "meta_description": meta_desc,
            "links": links[:100],
            "images": images[:100],
            "headings": headings,
            "items": [],
            "raw_text": None,
        }

    def _preview_content(self, soup, url=""):
        """Shared preview logic — enumerate DOM elements."""
        elements = []
        skip_tags = {"script", "style", "noscript", "meta", "link", "head", "html", "body"}
        for el in soup.find_all(True):
            if el.name in skip_tags:
                continue
            text = el.get_text(strip=True)
            if text and len(text) < 200:
                selectors = []
                if el.get("class"):
                    selectors.append(f"{el.name}.{'.'.join(el['class'])}")
                if el.get("id"):
                    selectors.append(f"#{el['id']}")
                selectors.append(el.name)

                elements.append({
                    "tag": el.name,
                    "text": text[:100],
                    "selector": selectors[0] if selectors else el.name,
                    "id": el.get("id"),
                    "class": " ".join(el.get("class", [])),
                })
                if len(elements) >= 100:
                    break
        return elements

    # ─── robots.txt ───────────────────────────────────────────────

    def check_robots_txt(self, url, user_agent="*"):
        """Check if scraping is allowed by robots.txt."""
        parsed = urlparse(url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"

        if robots_url in ROBOTS_CACHE:
            return ROBOTS_CACHE[robots_url]

        try:
            session = self._create_session()
            resp = session.get(robots_url, timeout=5)
            if resp.status_code != 200:
                ROBOTS_CACHE[robots_url] = {"allowed": True, "message": "No robots.txt found"}
                return ROBOTS_CACHE[robots_url]

            content = resp.text
            current_agent = None
            path = parsed.path or "/"
            disallowed = []

            for line in content.split("\n"):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.lower().startswith("user-agent:"):
                    current_agent = line.split(":", 1)[1].strip()
                elif line.lower().startswith("disallow:") and current_agent in (user_agent, "*"):
                    disallow_path = line.split(":", 1)[1].strip()
                    if disallow_path and path.startswith(disallow_path):
                        disallowed.append(disallow_path)

            if disallowed:
                result = {"allowed": False, "message": f"Disallowed by robots.txt: {disallowed}"}
            else:
                result = {"allowed": True, "message": "Allowed by robots.txt"}

            ROBOTS_CACHE[robots_url] = result
            return result
        except Exception:
            return {"allowed": True, "message": "Could not check robots.txt"}

    # ─── Static scraping ──────────────────────────────────────────

    def scrape_static(self, url, css_selectors=None, extract_all_text=False,
                      custom_headers=None, cookies=None, proxy=None):
        """Scrape website statis menggunakan requests + BeautifulSoup."""
        session = self._create_session(custom_headers, cookies, proxy)
        try:
            response = session.get(url, timeout=30)
            response.raise_for_status()
        except requests.RequestException as e:
            return {"error": f"Gagal mengakses URL: {str(e)}", "data": self._empty_data()}
        finally:
            session.close()

        soup = BeautifulSoup(response.text, "lxml")
        soup.url = url
        data = self._parse_html(soup, css_selectors, extract_all_text)

        return {
            "url": url,
            "data": data,
            "method": "static",
            "timestamp": __import__("datetime").datetime.now().isoformat(),
        }

    # ─── Dynamic scraping ─────────────────────────────────────────

    def scrape_dynamic(self, url, css_selectors=None, extract_all_text=False,
                       wait_time=3, custom_headers=None, cookies=None, proxy=None):
        """Scrape website dinamis menggunakan Playwright (headless browser)."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return {
                "error": "Playwright belum terinstall. Jalankan: pip install playwright && playwright install chromium",
                "data": self._empty_data(),
            }

        wait_time = self._clamp_wait_time(wait_time)
        browser = None
        try:
            with sync_playwright() as p:
                launch_args = {"headless": True}
                if proxy:
                    launch_args["proxy"] = {"server": proxy}
                browser = p.chromium.launch(**launch_args)

                context_args = {}
                if custom_headers:
                    context_args["extra_http_headers"] = custom_headers
                if cookies:
                    context_args["cookies"] = [
                        {"name": k, "value": v, "domain": urlparse(url).netloc, "path": "/"}
                        for k, v in cookies.items()
                    ]

                page = browser.new_page(**context_args)
                page.goto(url, wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(wait_time * 1000)
                content = page.content()
        except Exception as e:
            return {"error": f"Gagal scrape dynamic: {str(e)}", "data": self._empty_data()}
        finally:
            if browser:
                browser.close()

        soup = BeautifulSoup(content, "lxml")
        soup.url = url
        data = self._parse_html(soup, css_selectors, extract_all_text)

        return {
            "url": url,
            "data": data,
            "method": "dynamic",
            "timestamp": __import__("datetime").datetime.now().isoformat(),
        }

    # ─── Screenshot ───────────────────────────────────────────────

    def take_screenshot(self, url, full_page=True, wait_time=3, proxy=None):
        """Take a screenshot of a webpage using Playwright."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return {"error": "Playwright belum terinstall"}

        wait_time = self._clamp_wait_time(wait_time)
        browser = None
        try:
            import tempfile
            import os

            with sync_playwright() as p:
                launch_args = {"headless": True}
                if proxy:
                    launch_args["proxy"] = {"server": proxy}
                browser = p.chromium.launch(**launch_args)
                page = browser.new_page(viewport={"width": 1280, "height": 720})
                page.goto(url, wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(wait_time * 1000)

                tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
                page.screenshot(path=tmp.name, full_page=full_page)
                tmp.close()
                screenshot_path = tmp.name

                title = page.title()
        except Exception as e:
            return {"error": f"Gagal screenshot: {str(e)}"}
        finally:
            if browser:
                browser.close()

        return {
            "url": url,
            "title": title,
            "screenshot_path": screenshot_path,
            "method": "screenshot",
        }

    # ─── Preview ──────────────────────────────────────────────────

    def preview_url(self, url, method="auto", custom_headers=None, cookies=None, proxy=None):
        """Preview halaman sebelum scrape."""
        url = self._normalize_url(url)
        valid, err = self._validate_url(url)
        if not valid:
            return {"error": err}

        try:
            if method == "dynamic":
                return self._preview_dynamic(url, custom_headers, proxy)
            return self._preview_static(url, custom_headers, cookies, proxy)
        except Exception as e:
            return {"error": str(e)}

    def _preview_static(self, url, custom_headers=None, cookies=None, proxy=None):
        session = self._create_session(custom_headers, cookies, proxy)
        try:
            response = session.get(url, timeout=15)
            response.raise_for_status()
        finally:
            session.close()

        soup = BeautifulSoup(response.text, "lxml")
        elements = self._preview_content(soup, url)

        return {
            "url": url,
            "title": soup.title.string.strip() if soup.title and soup.title.string else "",
            "elements": elements,
            "method": "static",
        }

    def _preview_dynamic(self, url, custom_headers=None, proxy=None):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return {"error": "Playwright belum terinstall"}

        browser = None
        try:
            with sync_playwright() as p:
                launch_args = {"headless": True}
                if proxy:
                    launch_args["proxy"] = {"server": proxy}
                browser = p.chromium.launch(**launch_args)
                context_args = {}
                if custom_headers:
                    context_args["extra_http_headers"] = custom_headers
                page = browser.new_page(**context_args)
                page.goto(url, wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(2000)
                content = page.content()
                title = page.title()
        except Exception as e:
            return {"error": f"Gagal preview: {str(e)}"}
        finally:
            if browser:
                browser.close()

        soup = BeautifulSoup(content, "lxml")
        elements = self._preview_content(soup, url)

        return {
            "url": url,
            "title": title,
            "elements": elements,
            "method": "dynamic",
        }

    # ─── Bulk scraping ────────────────────────────────────────────

    def scrape_bulk(self, urls, css_selectors=None, method="auto",
                    extract_all_text=False, wait_time=3,
                    custom_headers=None, cookies=None, proxy=None):
        """Scrape multiple URLs sequentially."""
        results = []
        for url in urls:
            url = self._normalize_url(url)
            valid, err = self._validate_url(url)
            if not valid:
                results.append({"url": url, "error": err, "data": self._empty_data()})
                continue

            result = self.scrape(url, css_selectors, method, extract_all_text, wait_time,
                                 custom_headers, cookies, proxy)
            results.append(result)

        return {
            "results": results,
            "total": len(urls),
            "success": sum(1 for r in results if not r.get("error")),
            "failed": sum(1 for r in results if r.get("error")),
        }

    # ─── Main scrape ──────────────────────────────────────────────

    def scrape(self, url, css_selectors=None, method="auto", extract_all_text=False,
               wait_time=3, custom_headers=None, cookies=None, proxy=None):
        """Scrape dengan auto-detection atau method manual."""
        url = self._normalize_url(url)
        valid, err = self._validate_url(url)
        if not valid:
            return {"error": err, "data": self._empty_data()}

        if method == "dynamic":
            return self.scrape_dynamic(url, css_selectors, extract_all_text, wait_time,
                                       custom_headers, proxy)

        result = self.scrape_static(url, css_selectors, extract_all_text,
                                    custom_headers, cookies, proxy)

        if method == "auto" and not result.get("error"):
            data = result.get("data", {})
            if isinstance(data, dict) and not data.get("links") and not data.get("title") and not data.get("items"):
                logger.info("Auto-detect: static failed, trying dynamic for %s", url)
                dynamic_result = self.scrape_dynamic(url, css_selectors, extract_all_text,
                                                     wait_time, custom_headers, proxy)
                if not dynamic_result.get("error"):
                    return dynamic_result

        return result

    def _empty_data(self):
        return {
            "title": "",
            "meta_description": "",
            "links": [],
            "images": [],
            "headings": [],
            "items": [],
            "raw_text": None,
        }


# ─── Export utilities ─────────────────────────────────────────────


def export_to_csv(data):
    """Export data scraping ke CSV."""
    output = io.StringIO()

    if isinstance(data, dict):
        data = _flatten_dict_for_export(data)

    if isinstance(data, list):
        if not data:
            return ""
        if isinstance(data[0], dict):
            all_keys = []
            seen = set()
            for row in data:
                for k in row.keys():
                    if k not in seen:
                        all_keys.append(k)
                        seen.add(k)
            writer = csv.DictWriter(output, fieldnames=all_keys, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(data)
        else:
            for item in data:
                output.write(f"{item}\n")
    else:
        output.write(str(data))

    return output.getvalue()


def _flatten_dict_for_export(data):
    """Flatten a nested dict into rows for CSV export."""
    rows = []
    for key, value in data.items():
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    rows.append({"section": key, **item})
                else:
                    rows.append({"section": key, "value": str(item)})
        elif value is not None and value != "":
            rows.append({"section": key, "value": str(value)})
    return rows


def export_to_json(data):
    """Export data scraping ke JSON."""
    return json.dumps(data, indent=2, ensure_ascii=False)


def export_to_excel(data):
    """Export data scraping ke Excel (.xlsx)."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
    except ImportError:
        return None, "openpyxl belum terinstall. Jalankan: pip install openpyxl"

    wb = Workbook()

    if isinstance(data, dict) and "data" in data:
        scrape_data = data["data"]
    else:
        scrape_data = data

    if isinstance(scrape_data, dict):
        for key, value in scrape_data.items():
            if isinstance(value, list) and value:
                ws = wb.create_sheet(title=str(key)[:31])
                if isinstance(value[0], dict):
                    headers = list(value[0].keys())
                    ws.append(headers)
                    header_font = Font(bold=True)
                    header_fill = PatternFill(start_color="FFD700", fill_type="solid")
                    for col, h in enumerate(headers, 1):
                        cell = ws.cell(row=1, column=col)
                        cell.font = header_font
                        cell.fill = header_fill
                    for item in value:
                        ws.append([item.get(h, "") for h in headers])
                else:
                    ws.append(["value"])
                    ws.cell(1, 1).font = Font(bold=True)
                    for item in value:
                        ws.append([str(item)])
            elif value and not isinstance(value, list):
                ws = wb.create_sheet(title=str(key)[:31])
                ws.append([str(value)])
    elif isinstance(scrape_data, list) and scrape_data:
        ws = wb.active
        ws.title = "Results"
        if isinstance(scrape_data[0], dict):
            headers = list(scrape_data[0].keys())
            ws.append(headers)
            for item in scrape_data:
                ws.append([item.get(h, "") for h in headers])

    if "Sheet" in wb.sheetnames and len(wb.sheetnames) > 1:
        del wb["Sheet"]

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf, None
