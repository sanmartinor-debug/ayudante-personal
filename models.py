import time
from uuid import uuid4

from flask_login import UserMixin
from sqlalchemy import false
from werkzeug.security import generate_password_hash

from extensions import db


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(254), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    email_verified = db.Column(db.Boolean, nullable=False, default=False, server_default=false())
    is_admin = db.Column(db.Boolean, nullable=False, default=False, server_default=false())
    verification_token_hash = db.Column(db.String(64))
    verification_expires_at = db.Column(db.Float)
    auth_version = db.Column(db.Integer, nullable=False, default=0)
    reset_token_hash = db.Column(db.String(64))
    reset_expires_at = db.Column(db.Float)
    created_at = db.Column(db.Float, nullable=False, default=time.time)
    chats = db.relationship("Chat", back_populates="owner", cascade="all, delete-orphan")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password, method="scrypt")


class Chat(db.Model):
    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid4()))
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.Float, nullable=False, default=time.time)
    updated_at = db.Column(db.Float, nullable=False, default=time.time, onupdate=time.time)
    owner = db.relationship("User", back_populates="chats")
    messages = db.relationship("Message", back_populates="chat", cascade="all, delete-orphan", order_by="Message.created_at")


class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    chat_id = db.Column(db.String(36), db.ForeignKey("chat.id", ondelete="CASCADE"), nullable=False, index=True)
    role = db.Column(db.String(10), nullable=False)
    content = db.Column(db.Text, nullable=False)
    source_title = db.Column(db.String(500))
    source_url = db.Column(db.String(2000))
    created_at = db.Column(db.Float, nullable=False, default=time.time)
    chat = db.relationship("Chat", back_populates="messages")
