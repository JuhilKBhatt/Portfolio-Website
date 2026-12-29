# ./flask-server/portfolio_api/__init__.py
import logging

from flask import Flask, jsonify

from .config import Config
from .extensions import cache, cors, limiter
from .routes.github import github_bp
from .routes.health import health_bp


def create_app(overrides=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)

    cache.init_app(app)
    limiter.init_app(app)
    cors.init_app(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})

    app.register_blueprint(health_bp)
    app.register_blueprint(github_bp)

    @app.errorhandler(400)
    def bad_request_handler(_):
        return jsonify({"error": "Bad request"}), 400

    @app.errorhandler(404)
    def not_found_handler(_):
        return jsonify({"error": "Not found"}), 404

    @app.errorhandler(405)
    def method_not_allowed_handler(_):
        return jsonify({"error": "Method not allowed"}), 405

    @app.errorhandler(429)
    def ratelimit_handler(_):
        return jsonify({"error": "Rate limit exceeded. Please slow down and try again later."}), 429

    @app.errorhandler(500)
    def internal_error_handler(_):
        return jsonify({"error": "An internal error occurred."}), 500

    return app
