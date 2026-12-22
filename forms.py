from flask_wtf import FlaskForm
from flask_wtf.file import FileField
from wtforms import PasswordField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Email, EqualTo, Length


class RegistrationForm(FlaskForm):
    email = StringField(
        "Correo electrónico",
        validators=[
            DataRequired(message="Escribe tu correo electrónico."),
            Email(message="Revisa el correo; debe tener un formato válido, como nombre@gmail.com."),
            Length(max=254, message="El correo es demasiado largo."),
        ],
    )
    password = PasswordField(
        "Contraseña",
        validators=[
            DataRequired(message="Crea una contraseña."),
            Length(min=12, max=128, message="Usa una contraseña de entre 12 y 128 caracteres."),
        ],
    )
    confirm_password = PasswordField(
        "Repetir contraseña",
        validators=[
            DataRequired(message="Escribe la contraseña otra vez."),
            EqualTo("password", message="Las contraseñas no coinciden; vuelve a escribirlas."),
        ],
    )
    submit = SubmitField("Crear cuenta")


class LoginForm(FlaskForm):
    email = StringField(
        "Correo electrónico",
        validators=[
            DataRequired(message="Escribe tu correo electrónico."),
            Email(message="Revisa el correo; debe tener un formato válido, como nombre@gmail.com."),
            Length(max=254, message="El correo es demasiado largo."),
        ],
    )
    password = PasswordField("Contraseña", validators=[DataRequired(message="Escribe tu contraseña."), Length(max=128)])
    submit = SubmitField("Iniciar sesión")


class ForgotPasswordForm(FlaskForm):
    email = StringField(
        "Correo electrónico",
        validators=[
            DataRequired(message="Escribe tu correo electrónico."),
            Email(message="Revisa el correo; debe tener un formato válido, como nombre@gmail.com."),
            Length(max=254, message="El correo es demasiado largo."),
        ],
    )
    submit = SubmitField("Enviar enlace")


class VerificationForm(FlaskForm):
    submit = SubmitField("Confirmar correo")


class ResetPasswordForm(FlaskForm):
    password = PasswordField("Nueva contraseña", validators=[DataRequired(), Length(min=12, max=128)])
    confirm_password = PasswordField(
        "Repetir contraseña",
        validators=[DataRequired(), EqualTo("password", message="Las contraseñas no coinciden.")],
    )
    submit = SubmitField("Cambiar contraseña")


class ChatForm(FlaskForm):
    question = TextAreaField(
        "Tu pregunta",
        validators=[
            DataRequired(message="Escribe una pregunta."),
            Length(max=200, message="Acorta la pregunta a 200 caracteres como máximo."),
        ],
    )
    pdf = FileField("Adjuntar PDF")
    submit = SubmitField("Enviar")
