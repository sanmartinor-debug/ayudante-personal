import io
import unittest
from unittest.mock import patch
from urllib.parse import urlparse

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from werkzeug.datastructures import FileStorage

from app import create_app
from extensions import db
from models import Chat, Message
from services.answers import MathExpressionError, SafeMathParser, answer_from_pdf, search_web, try_solve_math


def create_text_pdf(text):
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    escaped_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped_text}) Tj ET".encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    output.seek(0)
    return output


class AnswerServiceTests(unittest.TestCase):
    def test_math_calculates_and_solves_equations(self):
        self.assertIn("84", try_solve_math("12 * 7").text)
        self.assertIn("x = 2", try_solve_math("2x + 3 = 7").text)
        self.assertIn("cualquier valor", try_solve_math("x=x").text.lower())

    def test_math_parser_rejects_code(self):
        with self.assertRaises(MathExpressionError):
            SafeMathParser().parse("__import__('os').system('whoami')")

    def test_web_answer_uses_one_relevant_source(self):
        results = [
            {"title": "Unrelated", "href": "https://example.com/other", "body": "Gardening advice."},
            {
                "title": "Solar energy",
                "href": "https://example.com/solar",
                "body": "Solar energy comes from sunlight. It can generate electricity.",
            },
        ]
        with patch("services.answers.DDGS") as search:
            search.return_value.text.return_value = results
            answer = search_web("How does solar energy work?")
        self.assertEqual(answer.source_title, "Solar energy")
        self.assertEqual(answer.source_url, "https://example.com/solar")
        self.assertIn("Solar energy", answer.text)

    def test_pdf_extracts_relevant_text_without_saving_document(self):
        upload = FileStorage(stream=create_text_pdf("The sun provides solar energy."), filename="solar.pdf")
        answer = answer_from_pdf(upload, "What provides solar energy?")
        self.assertIn("solar energy", answer.text.lower())
        self.assertEqual(answer.source_title, "PDF: solar.pdf")
        self.assertIsNone(answer.source_url)


class AccountAndChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app(
            {
                "TESTING": True,
                "WTF_CSRF_ENABLED": False,
                "RATELIMIT_ENABLED": False,
                "SECRET_KEY": "test-key-not-for-production",
                "SQLALCHEMY_DATABASE_URI": "sqlite://",
                "SMTP_HOST": "smtp.example.test",
                "SMTP_USERNAME": "test-user",
                "SMTP_PASSWORD": "test-password",
                "MAIL_FROM": "no-reply@example.test",
            }
        )

    def setUp(self):
        with self.app.app_context():
            db.drop_all()
            db.create_all()

    def _register(self, client, email):
        with patch("auth.send_verification_email") as send_email:
            response = client.post(
                "/register",
                data={
                    "email": email,
                    "password": "correct horse battery",
                    "confirm_password": "correct horse battery",
                },
            )
        self.assertEqual(response.status_code, 302)
        verification_path = urlparse(send_email.call_args.args[1]).path
        response = client.post(verification_path)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(client.get(verification_path).status_code, 400)

    def test_users_cannot_open_another_users_chat(self):
        owner = self.app.test_client()
        self._register(owner, "owner@example.com")
        response = owner.post("/chats", data={"question": "2 + 2"})
        self.assertEqual(response.status_code, 302)
        chat_id = urlparse(response.headers["Location"]).query.split("chat_id=")[1]

        other_user = self.app.test_client()
        self._register(other_user, "other@example.com")
        self.assertEqual(other_user.get(f"/?chat_id={chat_id}").status_code, 404)
        self.assertNotIn(b"Resultado: 4.", other_user.get("/").data)

    def test_password_reset_invalidates_existing_sessions(self):
        signed_in = self.app.test_client()
        self._register(signed_in, "reset@example.com")
        reset_client = self.app.test_client()
        with patch("auth.send_password_reset_email") as send_email:
            reset_client.post("/forgot-password", data={"email": "reset@example.com"})
        reset_url = send_email.call_args.args[1]
        reset_path = urlparse(reset_url).path
        token = reset_path.rsplit("/", 1)[1]
        response = reset_client.post(
            reset_path,
            data={
                "password": "an even better password",
                "confirm_password": "an even better password",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(signed_in.get("/").status_code, 302)
        self.assertEqual(reset_client.get(reset_path).status_code, 400)

    def test_account_requires_email_verification_before_login(self):
        client = self.app.test_client()
        with patch("auth.send_verification_email") as send_email:
            response = client.post(
                "/register",
                data={
                    "email": "pending@example.com",
                    "password": "correct horse battery",
                    "confirm_password": "correct horse battery",
                },
            )
        self.assertEqual(response.status_code, 302)
        login_response = client.post(
            "/login",
            data={"email": "pending@example.com", "password": "correct horse battery"},
        )
        self.assertEqual(login_response.status_code, 200)
        self.assertIn(b"Confirma tu correo", login_response.data)

        verification_path = urlparse(send_email.call_args.args[1]).path
        self.assertEqual(client.post(verification_path).status_code, 302)
        self.assertEqual(client.get("/").status_code, 200)

    def test_local_registration_works_without_smtp(self):
        local_app = create_app(
            {
                "TESTING": True,
                "WTF_CSRF_ENABLED": False,
                "RATELIMIT_ENABLED": False,
                "SECRET_KEY": "test-key-not-for-production",
                "SQLALCHEMY_DATABASE_URI": "sqlite://",
                "SMTP_HOST": "",
                "MAIL_FROM": "",
                "APP_ENV": "development",
                "AUTO_VERIFY_EMAIL": True,
            }
        )
        with local_app.app_context():
            db.create_all()
        client = local_app.test_client()
        response = client.post(
            "/register",
            data={
                "email": "local@example.com",
                "password": "correct horse battery",
                "confirm_password": "correct horse battery",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")
        self.assertEqual(client.get("/").status_code, 200)

    def test_admin_directory_is_restricted_and_does_not_show_passwords(self):
        admin_client = self.app.test_client()
        self._register(admin_client, "admin@example.com")
        regular_client = self.app.test_client()
        self._register(regular_client, "regular@example.com")

        result = self.app.test_cli_runner().invoke(
            args=["promote-admin", "admin@example.com"]
        )
        self.assertEqual(result.exit_code, 0, result.output)

        admin_response = admin_client.get("/admin/accounts")
        self.assertEqual(admin_response.status_code, 200)
        self.assertIn(b"regular@example.com", admin_response.data)
        self.assertNotIn(b"password_hash", admin_response.data)
        self.assertNotIn(b"correct horse battery", admin_response.data)
        self.assertEqual(regular_client.get("/admin/accounts").status_code, 403)

    def test_registration_validation_explains_how_to_fix_fields(self):
        response = self.app.test_client().post(
            "/register",
            data={
                "email": "not-an-email",
                "password": "short",
                "confirm_password": "different",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Revisa el correo".encode(), response.data)
        self.assertIn("12 y 128 caracteres".encode(), response.data)
        self.assertIn("no coinciden".encode(), response.data)

    def test_uploaded_pdf_text_is_not_persisted_in_chat(self):
        client = self.app.test_client()
        self._register(client, "pdf@example.com")
        upload = create_text_pdf("The sun provides solar energy.")
        response = client.post(
            "/chats",
            data={
                "question": "What provides solar energy?",
                "pdf": (upload, "solar.pdf"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            messages = db.session.query(Message).all()
            self.assertEqual(len(messages), 2)
            self.assertNotIn("The sun provides", messages[0].content)
            self.assertIn("solar energy", messages[1].content.lower())
            self.assertEqual(messages[1].source_title, "PDF: solar.pdf")


if __name__ == "__main__":
    unittest.main()
