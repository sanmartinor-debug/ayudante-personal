from flask import Blueprint, abort, render_template
from flask_login import current_user, login_required
from sqlalchemy import func, select

from extensions import db
from models import Chat, User


admin = Blueprint("admin", __name__)


@admin.get("/admin/accounts")
@login_required
def accounts():
    if not current_user.is_admin:
        abort(403)

    chat_counts = (
        select(Chat.owner_id.label("owner_id"), func.count(Chat.id).label("chat_count"))
        .group_by(Chat.owner_id)
        .subquery()
    )
    statement = (
        select(User, func.coalesce(chat_counts.c.chat_count, 0).label("chat_count"))
        .outerjoin(chat_counts, User.id == chat_counts.c.owner_id)
        .order_by(User.created_at.desc())
    )
    accounts = db.session.execute(statement).all()
    return render_template("admin/accounts.html", accounts=accounts)
