"""Flask application factory. Start with:  flask run  (from the backend folder)."""

from __future__ import annotations

from datetime import timedelta

from flask import Flask, jsonify
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

import config
import models
from routes.analyze import analyze_bp
from routes.auth import auth_bp
from routes.history import history_bp
from routes.meta import meta_bp
from routes.recommend import recommend_bp


def create_app(database_url: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 1_000_000  # Reject request bodies over 1 MB.
    # Login uses Flask's signed session cookie. JavaScript cannot read it (HttpOnly, the
    # default), and SameSite=Lax stops other websites sending it with POST or DELETE requests.
    app.config["SECRET_KEY"] = config.secret_key()
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=config.SESSION_LIFETIME_DAYS)
    # Only the local React development server may call this API from a browser.
    CORS(app, resources={r"/api/*": {"origins": ["http://localhost:5173", "http://127.0.0.1:5173"]}})

    models.init_db(database_url or config.DATABASE_URL)

    for blueprint in (analyze_bp, auth_bp, history_bp, meta_bp, recommend_bp):
        app.register_blueprint(blueprint, url_prefix="/api")

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify({"error": error.description}), error.code

    @app.errorhandler(Exception)
    def unexpected_error(error):
        app.logger.exception("Unhandled error")
        return jsonify({"error": "The server hit an unexpected problem. Please try again."}), 500

    return app


app = create_app()
