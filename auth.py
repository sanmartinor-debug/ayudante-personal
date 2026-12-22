import hashlib
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for, session
from flask_login import current_user, login_user, logout_user
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash

from extensions import db, limiter
from forms import ForgotPasswordForm, LoginForm, RegistrationForm, ResetPasswordForm, VerificationForm
from models import User


auth = Blueprint("auth", __name__)
PASSWORD_RESET_TTL_SECONDS = 30 * 60
EMAIL_VERIFICATION_TTL_SECONDS = 24 * 60 * 60


def establish_login(user):
    session.clear()
    session["auth_version"] = user.auth_version
    login_user(user, fresh=True)


def create_public_url(endpoint, **values):
    base_url = current_app.config["PUBLIC_BASE_URL"]
    if not base_url:
        base_url = request.url_root.rstrip("/")
    return base_url + url_for(endpoint, **values)


def send_password_reset_email(email, reset_url):
    message = EmailMessage()
    message["Subject"] = "Restablece tu contraseña"
    message["From"] = current_app.config["MAIL_FROM"]
    message["To"] = email
    message.set_content(
        "Recibimos una solicitud para cambiar la contraseña de tu cuenta.\n\n"
        f"Usa este enlace en los próximos 30 minutos:\n{reset_url}\n\n"
        "Si no solicitaste el cambio, puedes ignorar este mensaje."
    )

    context = ssl.create_default_context()
    with smtplib.SMTP(current_app.config["SMTP_HOST"], current_app.config["SMTP_PORT"], timeout=15) as server:
        server.starttls(context=context)
        username = current_app.config["SMTP_USERNAME"]
        if username:
            server.login(username, current_app.config["SMTP_PASSWORD"])
        server.send_message(message)


def send_verification_email(email, verification_url):
    message = EmailMessage()
    message["Subject"] = "Confirma tu correo"
    message["From"] = current_app.config["MAIL_FROM"]
    message["To"] = email
    message.set_content(
        "Para activar tu cuenta, confirma tu correo con este enlace en las próximas 24 horas:\n\n"
        f"{verification_url}\n\n"
        "Si no creaste esta cuenta, puedes ignorar este mensaje."
    )

    context = ssl.create_default_context()
    with smtplib.SMTP(current_app.config["SMTP_HOST"], current_app.config["SMTP_PORT"], timeout=15) as server:
        server.starttls(context=context)
        username = current_app.config["SMTP_USERNAME"]
        if username:
            server.login(username, current_app.config["SMTP_PASSWORD"])
        server.send_message(message)


def make_verification_token(user):
    token = secrets.token_urlsafe(32)
    user.verification_token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    user.verification_expires_at = time.time() + EMAIL_VERIFICATION_TTL_SECONDS
    db.session.commit()
    return token


def get_verification_user(token):
    if not token or len(token) > 128:
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    user = db.session.scalar(select(User).where(User.verification_token_hash == token_hash))
    if user is None or user.email_verified or not user.verification_expires_at:
        return None
    if user.verification_expires_at < time.time():
        return None
    return user


def make_reset_token(user):
    token = secrets.token_urlsafe(32)
    user.reset_token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    user.reset_expires_at = time.time() + PASSWORD_RESET_TTL_SECONDS
    db.session.commit()
    return token


def get_reset_user(token):
    if not token or len(token) > 128:
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    user = db.session.scalar(select(User).where(User.reset_token_hash == token_hash))
    if user is None or not user.reset_expires_at or user.reset_expires_at < time.time():
        return None
    return user


@auth.route("/register", methods=["GET", "POST"])
@limiter.limit("5 per hour")
def register():
    if current_user.is_authenticated:
        return redirect(url_for("chat.home"))
    form = RegistrationForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        if db.session.scalar(select(User.id).where(User.email == email)) is not None:
            form.email.errors.append("No se pudo crear una cuenta con ese correo. Verifica los datos o inicia sesión.")
        else:
            user = User(email=email)
            user.set_password(form.password.data)
            db.session.add(user)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                form.email.errors.append(
                    "No se pudo crear una cuenta con ese correo. Verifica los datos o inicia sesión."
                )
                return render_template("auth/register.html", form=form)
            email_configured = bool(current_app.config["SMTP_HOST"] and current_app.config["MAIL_FROM"])
            if not email_configured and current_app.config["AUTO_VERIFY_EMAIL"]:
                user.email_verified = True
                db.session.commit()
                establish_login(user)
                flash("Cuenta creada. Ya puedes empezar a usar tu ayudante.", "success")
                return redirect(url_for("chat.home"))

            token = make_verification_token(user)
            email_sent = False
            if not email_configured:
                current_app.logger.error("Account verification email was requested before SMTP was configured.")
            else:
                try:
                    verification_url = create_public_url("auth.verify_email", token=token)
                    send_verification_email(email, verification_url)
                    email_sent = True
                except (OSError, smtplib.SMTPException):
                    current_app.logger.exception("Could not send an account verification email.")
            if email_sent:
                flash("Cuenta creada. Confirma tu correo desde el enlace enviado para poder iniciar sesión.", "success")
            else:
                flash(
                    "La cuenta se creó, pero no pudimos enviar el enlace. Configura SMTP en .env y luego usa «Reenviar confirmación».",
                    "error",
                )
            return redirect(url_for("auth.login"))
    return render_template("auth/register.html", form=form)


@auth.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute")
def login():
    if current_user.is_authenticated:
        return redirect(url_for("chat.home"))
    form = LoginForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = db.session.scalar(select(User).where(User.email == email))
        if user is None or not check_password_hash(user.password_hash, form.password.data):
            form.password.errors.append(
                "No pudimos iniciar sesión. Revisa el correo y la contraseña; si la olvidaste, usa «Olvidé mi contraseña»."
            )
        elif not user.email_verified:
            can_activate_locally = (
                current_app.config["AUTO_VERIFY_EMAIL"]
                and not current_app.config["SMTP_HOST"]
                and not current_app.config["MAIL_FROM"]
            )
            if can_activate_locally:
                user.email_verified = True
                user.verification_token_hash = None
                user.verification_expires_at = None
                db.session.commit()
                establish_login(user)
                flash("Cuenta activada para uso local. Ya puedes empezar.", "success")
                return redirect(url_for("chat.home"))
            form.password.errors.append("Confirma tu correo antes de iniciar sesión; si no recibiste el enlace, reenvíalo.")
        else:
            establish_login(user)
            return redirect(url_for("chat.home"))
    return render_template("auth/login.html", form=form)


@auth.route("/verify-email/<token>", methods=["GET", "POST"])
@limiter.limit("10 per hour")
def verify_email(token):
    user = get_verification_user(token)
    if user is None:
        return render_template("error.html", message="El enlace no es válido o ya venció."), 400
    form = VerificationForm()
    if form.validate_on_submit():
        user.email_verified = True
        user.verification_token_hash = None
        user.verification_expires_at = None
        db.session.commit()
        establish_login(user)
        flash("Correo confirmado. Tu cuenta está activa.", "success")
        return redirect(url_for("chat.home"))
    return render_template("auth/verify_email.html", form=form)


@auth.route("/resend-verification", methods=["GET", "POST"])
@limiter.limit("5 per hour")
def resend_verification():
    form = ForgotPasswordForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = db.session.scalar(select(User).where(User.email == email))
        if user is not None and not user.email_verified:
            token = make_verification_token(user)
            if not current_app.config["SMTP_HOST"] or not current_app.config["MAIL_FROM"]:
                current_app.logger.error("Verification email resend requested before SMTP was configured.")
            else:
                try:
                    verification_url = create_public_url("auth.verify_email", token=token)
                    send_verification_email(email, verification_url)
                except (OSError, smtplib.SMTPException):
                    current_app.logger.exception("Could not resend an account verification email.")
        flash("Si la cuenta necesita confirmación, enviaremos un nuevo enlace a ese correo.", "success")
        return redirect(url_for("auth.resend_verification"))
    return render_template("auth/resend_verification.html", form=form)


@auth.post("/logout")
def logout():
    if current_user.is_authenticated:
        logout_user()
    session.clear()
    flash("Cerraste sesión.", "success")
    return redirect(url_for("auth.login"))


@auth.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit("5 per hour")
def forgot_password():
    form = ForgotPasswordForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = db.session.scalar(select(User).where(User.email == email))
        if user is not None and user.email_verified:
            token = make_reset_token(user)
            if not current_app.config["SMTP_HOST"] or not current_app.config["MAIL_FROM"]:
                current_app.logger.error("Password reset email was requested before SMTP was configured.")
            else:
                try:
                    send_password_reset_email(email, create_public_url("auth.reset_password", token=token))
                except (OSError, smtplib.SMTPException):
                    current_app.logger.exception("Could not send a password reset email.")
        if current_app.config["APP_ENV"] == "development" and (
            not current_app.config["SMTP_HOST"] or not current_app.config["MAIL_FROM"]
        ):
            flash(
                "No se puede enviar el enlace todavía. Configura SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD y MAIL_FROM en .env, y vuelve a intentarlo.",
                "error",
            )
        else:
            flash("Si existe una cuenta con ese correo, recibirás instrucciones para restablecer la contraseña.", "success")
        return redirect(url_for("auth.forgot_password"))
    return render_template("auth/forgot_password.html", form=form)


@auth.route("/reset-password/<token>", methods=["GET", "POST"])
@limiter.limit("10 per hour")
def reset_password(token):
    user = get_reset_user(token)
    if user is None:
        return render_template("error.html", message="El enlace no es válido o ya venció."), 400

    form = ResetPasswordForm()
    if form.validate_on_submit():
        user.set_password(form.password.data)
        user.reset_token_hash = None
        user.reset_expires_at = None
        user.auth_version += 1
        db.session.commit()
        flash("Contraseña actualizada. Ya puedes iniciar sesión.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/reset_password.html", form=form)
