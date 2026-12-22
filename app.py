import os
from datetime import datetime, timezone
from pathlib import Path

import click
from flask import Flask, jsonify, render_template, session
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.middleware.proxy_fix import ProxyFix

from dotenv import load_dotenv

from extensions import csrf, db, limiter, login_manager, migrate
from models import User


load_dotenv()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    app_env = os.getenv("APP_ENV", "development").lower()
    production = app_env == "production"
    secret_key = os.getenv("SECRET_KEY")
    if production and not secret_key:
        raise RuntimeError("Falta SECRET_KEY. Añádela como variable privada del servicio; genérala con `python -c \"import secrets; print(secrets.token_hex(32))\"`.")

    database_url = os.getenv("DATABASE_URL")
    if database_url and database_url.startswith("postgres://"):
        database_url = database_url.replace("postgres://", "postgresql+psycopg://", 1)
    elif database_url and database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    if not database_url:
        database_url = "sqlite:///" + str(Path(app.instance_path) / "assistant.db").replace("\\", "/")

    public_base_url = os.getenv("PUBLIC_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL", "")
    trusted_hosts = [host.strip() for host in os.getenv("TRUSTED_HOSTS", "").split(",") if host.strip()]
    if not trusted_hosts and public_base_url:
        from urllib.parse import urlsplit

        hostname = urlsplit(public_base_url).hostname
        if hostname:
            trusted_hosts = [hostname]
    try:
        smtp_port = int(os.getenv("SMTP_PORT", "587"))
    except ValueError as error:
        raise RuntimeError("SMTP_PORT debe ser un número, normalmente 587 para STARTTLS.") from error
    app.config.update(
        SECRET_KEY=secret_key or os.urandom(32),
        APP_ENV=app_env,
        SQLALCHEMY_DATABASE_URI=database_url,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True},
        MAX_CONTENT_LENGTH=12 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=production,
        SESSION_COOKIE_SAMESITE="Lax",
        REMEMBER_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_SECURE=production,
        REMEMBER_COOKIE_SAMESITE="Lax",
        WTF_CSRF_TIME_LIMIT=3600,
        RATELIMIT_STORAGE_URI=os.getenv("RATELIMIT_STORAGE_URI", "memory://"),
        PUBLIC_BASE_URL=public_base_url.rstrip("/"),
        SMTP_HOST=os.getenv("SMTP_HOST", ""),
        SMTP_PORT=smtp_port,
        SMTP_USERNAME=os.getenv("SMTP_USERNAME", ""),
        SMTP_PASSWORD=os.getenv("SMTP_PASSWORD", ""),
        MAIL_FROM=os.getenv("MAIL_FROM", ""),
        AUTO_VERIFY_EMAIL=(
            app_env == "development"
            and os.getenv("AUTO_VERIFY_EMAIL", "true").lower() == "true"
        ),
        TRUSTED_HOSTS=trusted_hosts or None,
    )
    if test_config:
        app.config.update(test_config)

    if production:
        required = {
            "DATABASE_URL": database_url,
            "PUBLIC_BASE_URL": public_base_url,
            "SMTP_HOST": app.config["SMTP_HOST"],
            "SMTP_USERNAME": app.config["SMTP_USERNAME"],
            "SMTP_PASSWORD": app.config["SMTP_PASSWORD"],
            "MAIL_FROM": app.config["MAIL_FROM"],
        }
        missing = [key for key, value in required.items() if not value]
        if missing:
            raise RuntimeError(
                "Faltan variables de producción: "
                + ", ".join(missing)
                + ". Agrégalas en la configuración privada de Render y vuelve a desplegar."
            )

    db.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    login_manager.init_app(app)
    migrate.init_app(app, db)
    if production:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    @login_manager.user_loader
    def load_user(user_id):
        try:
            user = db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None
        if user is None or user.auth_version != session.get("auth_version"):
            return None
        return user

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Content-Security-Policy", "default-src 'self'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'")
        if production:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.template_filter("datetimeformat")
    def format_datetime(timestamp):
        return datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    @app.errorhandler(413)
    def file_too_large(_error):
        return render_template("error.html", message="El archivo supera el límite de 12 MB."), 413

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template(
            "error.html",
            message="No tienes permiso para esta página. Inicia sesión con la cuenta autorizada.",
        ), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template(
            "error.html",
            message="No encontramos esa página o conversación. Vuelve al inicio y elige una de tus conversaciones.",
        ), 404

    @app.errorhandler(429)
    def too_many_requests(_error):
        return render_template(
            "error.html",
            message="Hubo demasiados intentos en poco tiempo. Espera un momento y vuelve a intentarlo.",
        ), 429

    @app.get("/healthz")
    def health():
        try:
            db.session.execute(text("SELECT 1"))
        except SQLAlchemyError:
            app.logger.exception("Health check failed while connecting to the database.")
            return jsonify(status="unavailable"), 503
        return jsonify(status="ok")

    from auth import auth
    from admin import admin
    from chat import chat

    app.register_blueprint(auth)
    app.register_blueprint(admin)
    app.register_blueprint(chat)

    @app.cli.command("promote-admin")
    @click.argument("email")
    def promote_admin(email):
        user = db.session.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            raise click.ClickException("No existe esa cuenta. Primero crea la cuenta y confirma el correo.")
        if not user.email_verified:
            raise click.ClickException("La cuenta aún no confirmó su correo; verifícala antes de hacerla administradora.")
        if user.is_admin:
            click.echo("La cuenta ya es administradora.")
            return
        user.is_admin = True
        db.session.commit()
        click.echo(f"Permisos de administración activados para {user.email}.")

    return app

app = create_app()


if __name__ == "__main__":
    app.run()
