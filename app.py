"""EZN application factory and entrypoint."""

from __future__ import annotations

import logging

from authlib.integrations.flask_client import OAuth
from flask import Flask, g, session
from werkzeug.middleware.proxy_fix import ProxyFix

from pathlib import Path

from blueprints.auth import auth_bp
from blueprints.calls import calls_bp
from blueprints.contacts import contacts_bp
from blueprints.main import main_bp
from blueprints.profile import profile_bp
from blueprints.subscriptions import subscriptions_bp
from blueprints.translate import translate_bp
from blueprints.verification import verification_bp
from config import Config
from db import close_db, init_db
from services import auth_service
from utils.security import ensure_csrf_token


def create_app(config_class: type[Config] = Config) -> Flask:
    app = Flask(__name__)
    config = config_class()
    app.config.from_object(config)
    app.config["GOOGLE_OAUTH_ENABLED"] = config.google_oauth_enabled
    app.config["DATABASE_PATH"] = config.DATABASE_PATH

    # ngrok / reverse proxies: trust X-Forwarded-* so HTTPS + host are correct
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    logging.basicConfig(level=logging.INFO)

    Path(app.root_path, config.UPLOAD_FOLDER).mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)

    oauth = OAuth(app)
    if config.google_oauth_enabled:
        oauth.register(
            name="google",
            client_id=config.GOOGLE_CLIENT_ID,
            client_secret=config.GOOGLE_CLIENT_SECRET,
            server_metadata_url=(
                "https://accounts.google.com/.well-known/openid-configuration"
            ),
            client_kwargs={"scope": "openid email profile"},
        )
    app.extensions["oauth"] = oauth

    @app.before_request
    def load_logged_in_user() -> None:
        user_id = session.get("user_id")
        g.user = auth_service.get_user_by_id(user_id) if user_id else None

    @app.context_processor
    def inject_globals():
        return {
            "csrf_token": ensure_csrf_token,
            "google_oauth_enabled": app.config.get("GOOGLE_OAUTH_ENABLED", False),
            "current_user": g.get("user"),
        }

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(verification_bp)
    app.register_blueprint(subscriptions_bp)
    app.register_blueprint(contacts_bp)
    app.register_blueprint(calls_bp)
    app.register_blueprint(translate_bp)

    with app.app_context():
        init_db()

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
