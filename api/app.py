import logging
import os
import secrets
import time

from flask import Flask, g, jsonify, request, send_from_directory
from flask_cors import CORS

import config
from routes import bp
from schema import init_schema

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
                    datefmt="%H:%M:%S")
logging.getLogger("urllib3").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)

VERSION = "5.45.0"
FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "web")


def create_app() -> Flask:
    app = Flask(__name__, static_folder=None)
    app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
    app.config["MAX_CONTENT_LENGTH"] = 150 * 1024 * 1024  # export Spotify (zip)
    is_prod = bool(os.getenv("RENDER") or os.getenv("FLASK_ENV") == "production")
    app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=is_prod, SESSION_COOKIE_HTTPONLY=True)
    CORS(app, origins=[config.FRONTEND_URL], allow_headers=["Content-Type", "Authorization"],
         methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"])
    app.register_blueprint(bp)
    init_schema()
    try:
        from services.auth import encrypt_existing
        encrypt_existing()
    except Exception as e:
        logging.getLogger("app").warning("token encryption at startup failed: %s", e)
    if is_prod:
        from services import jobs as _jobs
        _jobs.mark_orphans()

    @app.before_request
    def _t0():
        g.t0 = time.monotonic()

    @app.after_request
    def _no_cache(resp):
        # Les réponses de l'API ne doivent jamais être servies depuis le cache
        # du navigateur (Safari) : sinon un changement n'apparaît qu'après
        # rechargement de la page.
        if request.path.startswith("/api") or request.path.startswith("/auth"):
            resp.headers["Cache-Control"] = "no-store"
            dt = time.monotonic() - g.get("t0", time.monotonic())
            if dt > 1.5:
                logging.getLogger("app").info("slow %s %s: %.2fs", request.method, request.path, dt)
        return resp

    @app.errorhandler(Exception)
    def on_error(e):
        from werkzeug.exceptions import HTTPException
        if isinstance(e, HTTPException):
            return jsonify({"error": e.description, "data": None}), e.code
        logging.getLogger("app").exception("Unhandled error")
        return jsonify({"error": f"{type(e).__name__}: {str(e)[:300]}", "data": None}), 500

    @app.route("/api")
    def home():
        return jsonify({"error": None, "data": {"message": "Musester API is running", "version": VERSION}})

    @app.route("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.route("/<path:filename>")
    def static_files(filename):
        return send_from_directory(FRONTEND_DIR, filename)

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=config.PORT, threaded=True)
