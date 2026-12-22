from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import select

from ddgs.exceptions import DDGSException, RatelimitException, TimeoutException

from extensions import db, limiter
from forms import ChatForm
from models import Chat, Message
from services.answers import PDFQuestionError, answer_from_pdf, search_web, try_solve_math


chat = Blueprint("chat", __name__)


def _owned_chat(chat_id):
    conversation = db.session.scalar(
        select(Chat).where(Chat.id == chat_id, Chat.owner_id == current_user.id)
    )
    if conversation is None:
        abort(404)
    return conversation


def _chat_list():
    return db.session.scalars(
        select(Chat)
        .where(Chat.owner_id == current_user.id)
        .order_by(Chat.updated_at.desc())
    ).all()


def _answer(question, pdf):
    if pdf and pdf.filename:
        return answer_from_pdf(pdf, question)
    math_answer = try_solve_math(question)
    if math_answer is not None:
        return math_answer
    return search_web(question)


def _submit_message(conversation, form, is_new=False):
    question = form.question.data.strip()
    pdf = form.pdf.data
    try:
        answer = _answer(question, pdf)
    except PDFQuestionError as error:
        db.session.rollback()
        flash(str(error), "error")
        return redirect(url_for("chat.home", chat_id=None if is_new else conversation.id, new="1" if is_new else None))
    except RatelimitException:
        answer = None
        error_message = "El buscador está recibiendo demasiadas consultas. Inténtalo de nuevo más tarde."
    except TimeoutException:
        answer = None
        error_message = "La búsqueda tardó demasiado. Comprueba tu conexión e inténtalo otra vez."
    except DDGSException:
        answer = None
        error_message = "No se pudo completar la búsqueda. Inténtalo de nuevo más tarde."
        current_app.logger.exception("No se pudo completar una búsqueda.")

    conversation.title = " ".join(question.split())[:120]
    db.session.add(Message(chat=conversation, role="user", content=question[:10_000]))
    if answer is not None:
        db.session.add(
            Message(
                chat=conversation,
                role="assistant",
                content=answer.text[:10_000],
                source_title=answer.source_title,
                source_url=answer.source_url,
            )
        )
    db.session.commit()
    if answer is None:
        flash(error_message, "error")
    return redirect(url_for("chat.home", chat_id=conversation.id))


@chat.get("/")
@login_required
def home():
    chats = _chat_list()
    conversation = None
    if request.args.get("new") != "1":
        chat_id = request.args.get("chat_id")
        if chat_id:
            conversation = _owned_chat(chat_id)
        elif chats:
            conversation = chats[0]
    return render_template(
        "chat/home.html",
        chats=chats,
        conversation=conversation,
        form=ChatForm(),
    )


@chat.post("/chats")
@login_required
@limiter.limit("30 per minute")
def create_chat():
    form = ChatForm()
    if not form.validate_on_submit():
        flash("Escribe una pregunta de hasta 200 caracteres.", "error")
        return redirect(url_for("chat.home", new="1"))
    conversation = Chat(owner=current_user, title="Nueva conversación")
    db.session.add(conversation)
    db.session.flush()
    return _submit_message(conversation, form, is_new=True)


@chat.post("/chats/<chat_id>")
@login_required
@limiter.limit("30 per minute")
def send_message(chat_id):
    conversation = _owned_chat(chat_id)
    form = ChatForm()
    if not form.validate_on_submit():
        flash("Escribe una pregunta de hasta 200 caracteres.", "error")
        return redirect(url_for("chat.home", chat_id=conversation.id))
    return _submit_message(conversation, form)


@chat.post("/chats/<chat_id>/delete")
@login_required
def delete_chat(chat_id):
    conversation = _owned_chat(chat_id)
    db.session.delete(conversation)
    db.session.commit()
    flash("Conversación eliminada.", "success")
    return redirect(url_for("chat.home", new="1"))
