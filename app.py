import io
import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from flask import Flask, g, jsonify, render_template, request, send_file
from flask_cors import CORS

from config import Config
from scraper import WebScraper, export_to_csv, export_to_excel, export_to_json

logger = logging.getLogger(__name__)


# ─── Database helpers ─────────────────────────────────────────────


def init_db(app):
    db_path = app.config["DB_PATH"]
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            method TEXT DEFAULT 'auto',
            css_selectors TEXT,
            result TEXT NOT NULL,
            status TEXT DEFAULT 'success',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()
    logger.info("Database initialized at %s", db_path)


@contextmanager
def get_db(app):
    """Context manager for database connections — prevents leaks."""
    db_path = app.config["DB_PATH"]
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def save_history(app, url, method, selectors, result, status):
    max_history = app.config["MAX_HISTORY"]
    with get_db(app) as conn:
        conn.execute(
            "INSERT INTO history (url, method, css_selectors, result, status) VALUES (?, ?, ?, ?, ?)",
            (url, method, json.dumps(selectors or []), json.dumps(result, ensure_ascii=False), status),
        )
        # Prune old entries
        conn.execute(
            "DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT ?)",
            (max_history,),
        )
        conn.commit()


# ─── App Factory ──────────────────────────────────────────────────


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if config:
        app.config.update(config)

    CORS(app)

    # Logging
    logging.basicConfig(
        level=getattr(logging, app.config["LOG_LEVEL"], logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Rate limiting (optional)
    try:
        from flask_limiter import Limiter
        from flask_limiter.util import get_remote_address
        limiter = Limiter(get_remote_address, app=app, default_limits=[app.config["RATE_LIMIT"]])
        logger.info("Rate limiting enabled: %s", app.config["RATE_LIMIT"])
    except ImportError:
        limiter = None
        logger.warning("flask-limiter not installed, rate limiting disabled")

    # Init DB
    init_db(app)

    scraper = WebScraper()

    # ─── Helpers ───────────────────────────────────────────────

    def safe_get_json():
        """Parse request JSON safely, return None on failure."""
        data = request.get_json(silent=True)
        if data is None:
            return None
        return data

    # ─── Routes ───────────────────────────────────────────────

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/scrape", methods=["POST"])
    def api_scrape():
        data = safe_get_json()
        if data is None:
            return jsonify({"error": "Invalid JSON request body"}), 400
        url = data.get("url", "").strip()
        css_selectors = data.get("css_selectors", [])
        method = data.get("method", "auto")
        extract_all_text = data.get("extract_all_text", False)
        wait_time = data.get("wait_time", app.config["DEFAULT_WAIT_TIME"])
        custom_headers = data.get("custom_headers") or None
        cookies = data.get("cookies") or None
        proxy = data.get("proxy") or None

        if not url:
            return jsonify({"error": "URL harus diisi"}), 400

        selectors = [s.strip() for s in css_selectors if s.strip()] if css_selectors else None

        logger.info("Scrape request: url=%s method=%s selectors=%s", url, method, selectors)

        result = scraper.scrape(url, selectors, method, extract_all_text, wait_time,
                                custom_headers, cookies, proxy)

        status = "error" if result.get("error") else "success"
        save_history(app, url, method, selectors, result, status)

        return jsonify(result)

    @app.route("/api/scrape-batch", methods=["POST"])
    def api_scrape_batch():
        data = safe_get_json()
        if data is None:
            return jsonify({"error": "Invalid JSON request body"}), 400
        urls = data.get("urls", [])
        css_selectors = data.get("css_selectors", [])
        method = data.get("method", "auto")
        extract_all_text = data.get("extract_all_text", False)
        wait_time = data.get("wait_time", app.config["DEFAULT_WAIT_TIME"])
        custom_headers = data.get("custom_headers") or None
        cookies = data.get("cookies") or None
        proxy = data.get("proxy") or None

        if not urls:
            return jsonify({"error": "Minimal 1 URL harus diisi"}), 400

        selectors = [s.strip() for s in css_selectors if s.strip()] if css_selectors else None

        logger.info("Batch scrape request: %d urls", len(urls))

        result = scraper.scrape_bulk(urls, selectors, method, extract_all_text, wait_time,
                                     custom_headers, cookies, proxy)

        save_history(app, f"batch:{len(urls)} urls", method, selectors, result, "success")
        return jsonify(result)

    @app.route("/api/preview", methods=["POST"])
    def api_preview():
        data = safe_get_json()
        if data is None:
            return jsonify({"error": "Invalid JSON request body"}), 400
        url = data.get("url", "").strip()
        method = data.get("method", "auto")
        custom_headers = data.get("custom_headers") or None
        cookies = data.get("cookies") or None
        proxy = data.get("proxy") or None

        if not url:
            return jsonify({"error": "URL harus diisi"}), 400

        result = scraper.preview_url(url, method, custom_headers, cookies, proxy)
        return jsonify(result)

    @app.route("/api/screenshot", methods=["POST"])
    def api_screenshot():
        data = safe_get_json()
        if data is None:
            return jsonify({"error": "Invalid JSON request body"}), 400
        url = data.get("url", "").strip()
        full_page = data.get("full_page", True)
        wait_time = data.get("wait_time", app.config["DEFAULT_WAIT_TIME"])
        proxy = data.get("proxy") or None

        if not url:
            return jsonify({"error": "URL harus diisi"}), 400

        if not url.startswith(("http://", "https://")):
            url = "https://" + url

        logger.info("Screenshot request: url=%s", url)

        result = scraper.take_screenshot(url, full_page, wait_time, proxy)

        if result.get("error"):
            return jsonify(result), 500

        screenshot_path = result.get("screenshot_path")
        if screenshot_path and os.path.exists(screenshot_path):
            return send_file(screenshot_path, mimetype="image/png",
                             as_attachment=True,
                             download_name=f"screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")

        return jsonify({"error": "Screenshot file not found"}), 500

    @app.route("/api/robots", methods=["POST"])
    def api_robots():
        data = safe_get_json()
        if data is None:
            return jsonify({"error": "Invalid JSON request body"}), 400
        url = data.get("url", "").strip()
        if not url:
            return jsonify({"error": "URL harus diisi"}), 400
        result = scraper.check_robots_txt(url)
        return jsonify(result)

    @app.route("/api/history", methods=["GET"])
    def api_history():
        q = request.args.get("q", "").strip()
        try:
            page = max(1, int(request.args.get("page", 1)))
        except (TypeError, ValueError):
            page = 1
        try:
            per_page = min(50, max(1, int(request.args.get("per_page", 20))))
        except (TypeError, ValueError):
            per_page = 20
        offset = (page - 1) * per_page

        with get_db(app) as conn:
            if q:
                total = conn.execute(
                    "SELECT COUNT(*) as cnt FROM history WHERE url LIKE ?", (f"%{q}%",)
                ).fetchone()["cnt"]
                rows = conn.execute(
                    "SELECT id, url, method, css_selectors, status, created_at FROM history "
                    "WHERE url LIKE ? ORDER BY id DESC LIMIT ? OFFSET ?",
                    (f"%{q}%", per_page, offset),
                ).fetchall()
            else:
                total = conn.execute("SELECT COUNT(*) as cnt FROM history").fetchone()["cnt"]
                rows = conn.execute(
                    "SELECT id, url, method, css_selectors, status, created_at FROM history "
                    "ORDER BY id DESC LIMIT ? OFFSET ?",
                    (per_page, offset),
                ).fetchall()

        history = []
        for row in rows:
            history.append({
                "id": row["id"],
                "url": row["url"],
                "method": row["method"],
                "css_selectors": json.loads(row["css_selectors"]) if row["css_selectors"] else [],
                "status": row["status"],
                "created_at": row["created_at"],
            })

        return jsonify({
            "items": history,
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": max(1, (total + per_page - 1) // per_page),
        })

    @app.route("/api/history/<int:history_id>", methods=["GET"])
    def api_history_detail(history_id):
        with get_db(app) as conn:
            row = conn.execute("SELECT * FROM history WHERE id = ?", (history_id,)).fetchone()

        if not row:
            return jsonify({"error": "Riwayat tidak ditemukan"}), 404

        return jsonify({
            "id": row["id"],
            "url": row["url"],
            "method": row["method"],
            "css_selectors": json.loads(row["css_selectors"]) if row["css_selectors"] else [],
            "result": json.loads(row["result"]),
            "status": row["status"],
            "created_at": row["created_at"],
        })

    @app.route("/api/history/<int:history_id>", methods=["DELETE"])
    def api_delete_history(history_id):
        with get_db(app) as conn:
            conn.execute("DELETE FROM history WHERE id = ?", (history_id,))
            conn.commit()
        return jsonify({"message": "Berhasil dihapus"})

    @app.route("/api/export", methods=["POST"])
    def api_export():
        data = safe_get_json()
        if data is None:
            return jsonify({"error": "Invalid JSON request body"}), 400
        result = data.get("result")
        format_type = data.get("format", "csv")

        if not result:
            return jsonify({"error": "Tidak ada data untuk diexport"}), 400

        scrape_data = result.get("data", result)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        if format_type == "csv":
            csv_content = export_to_csv(scrape_data)
            buf = io.BytesIO(csv_content.encode("utf-8-sig"))
            return send_file(buf, mimetype="text/csv", as_attachment=True,
                             download_name=f"scrape_{timestamp}.csv")

        elif format_type == "json":
            json_content = export_to_json(result)
            buf = io.BytesIO(json_content.encode("utf-8"))
            return send_file(buf, mimetype="application/json", as_attachment=True,
                             download_name=f"scrape_{timestamp}.json")

        elif format_type == "xlsx":
            buf, err = export_to_excel(result)
            if err:
                return jsonify({"error": err}), 500
            return send_file(buf, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             as_attachment=True, download_name=f"scrape_{timestamp}.xlsx")

        return jsonify({"error": "Format tidak didukung"}), 400

    return app


# ─── Entry point ──────────────────────────────────────────────────

if __name__ == "__main__":
    app = create_app()
    print("=" * 50)
    print(f"  Web Scraper — http://{app.config['FLASK_HOST']}:{app.config['FLASK_PORT']}")
    print("=" * 50)
    app.run(
        host=app.config["FLASK_HOST"],
        port=app.config["FLASK_PORT"],
        debug=app.config["FLASK_DEBUG"],
    )
