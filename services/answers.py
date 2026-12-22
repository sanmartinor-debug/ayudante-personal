import ast
import math
import re
from dataclasses import dataclass

import sympy
from ddgs import DDGS
from pypdf import PdfReader
from pypdf.errors import PdfReadError


MAX_PDF_PAGES = 80
MAX_PDF_TEXT = 100_000
MAX_MATH_LENGTH = 200
MAX_MATH_NODES = 64
MAX_POWER = 12


@dataclass
class Answer:
    text: str
    source_title: str | None = None
    source_url: str | None = None


class PDFQuestionError(ValueError):
    pass


class MathExpressionError(ValueError):
    pass


class SafeMathParser:
    def __init__(self):
        self.node_count = 0

    def parse(self, expression):
        expression = expression.strip()
        if len(expression) > MAX_MATH_LENGTH:
            raise MathExpressionError("La expresión matemática es demasiado larga.")
        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as error:
            raise MathExpressionError("No pude interpretar esa expresión matemática.") from error
        return self._convert(tree.body)

    def _convert(self, node):
        self.node_count += 1
        if self.node_count > MAX_MATH_NODES:
            raise MathExpressionError("La expresión matemática es demasiado compleja.")
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            if abs(node.value) > 10**100 or (
                isinstance(node.value, float) and not math.isfinite(node.value)
            ):
                raise MathExpressionError("Ese número está fuera del rango permitido.")
            return sympy.Integer(node.value) if isinstance(node.value, int) else sympy.Float(node.value)
        if isinstance(node, ast.Name) and node.id in {"x", "y", "z"}:
            return sympy.Symbol(node.id)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = self._convert(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        if isinstance(node, ast.BinOp):
            left = self._convert(node.left)
            right = self._convert(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise MathExpressionError("No se puede dividir entre cero.")
                return left / right
            if isinstance(node.op, ast.Pow):
                if not right.is_number or right.is_integer is not True or abs(int(right)) > MAX_POWER:
                    raise MathExpressionError(f"Solo se permiten potencias enteras entre -{MAX_POWER} y {MAX_POWER}.")
                return left**right
        raise MathExpressionError("Solo se permiten números, x/y/z y operaciones aritméticas básicas.")


def _normalize_math(text):
    text = text.strip().lower().replace("×", "*").replace("÷", "/").replace("−", "-").replace("^", "**")
    text = re.sub(r"(?<=\d)(?=[xyz(])", "*", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<=[xyz)])(?=[xyz(0-9])", "*", text, flags=re.IGNORECASE)
    return text


def try_solve_math(question):
    text = re.sub(r"^(?:por favor\s+)?(?:calcula|calcular|resuelve|resolver|soluciona)\s+", "", question.strip(), flags=re.IGNORECASE)
    text = re.sub(r"^(?:cu[aá]nto es|cu[aá]l es)\s+", "", text, flags=re.IGNORECASE)
    has_equation = "=" in text
    looks_like_expression = bool(re.fullmatch(r"[\dxyzXYZ\s.+*/^()\-]+", text))
    if not has_equation and not looks_like_expression:
        return None
    if text.count("=") > 1:
        return Answer("No puedo resolver una cadena de igualdades; escribe una sola ecuación.")

    normalized = _normalize_math(text)
    parser = SafeMathParser()
    try:
        if has_equation:
            left_text, right_text = normalized.split("=", 1)
            left = parser.parse(left_text)
            right = parser.parse(right_text)
            symbols = sorted(left.free_symbols | right.free_symbols, key=str)
            difference = sympy.simplify(left - right)
            if difference == 0:
                if symbols:
                    return Answer(f"La igualdad se cumple para cualquier valor de {symbols[0]}.")
                return Answer("La igualdad es verdadera.")
            if not symbols:
                answer = "La igualdad es verdadera." if difference == 0 else "La igualdad es falsa."
                return Answer(answer)
            if len(symbols) != 1:
                return Answer("Para resolver una ecuación, usa una sola incógnita (x, y o z).")
            variable = symbols[0]
            try:
                polynomial = sympy.Poly(left - right, variable)
            except sympy.PolynomialError:
                return Answer("Por ahora solo puedo resolver ecuaciones polinómicas.")
            if polynomial.degree() > 6:
                return Answer("Por ahora resuelvo ecuaciones de grado 6 o menor.")
            solutions = sympy.solve(polynomial.as_expr(), variable)
            if not solutions:
                return Answer("No encontré soluciones para esa ecuación.")
            rendered = ", ".join(f"{variable} = {sympy.sstr(value)}" for value in solutions)
            return Answer(f"Solución: {rendered}.")

        expression = parser.parse(normalized)
        if expression.free_symbols:
            return Answer(f"La expresión simplificada es: {sympy.sstr(sympy.simplify(expression))}.")
        value = sympy.simplify(expression)
        return Answer(f"Resultado: {sympy.sstr(value)}.")
    except MathExpressionError as error:
        return Answer(str(error))


def _words(text):
    return {
        word.lower()
        for word in re.findall(r"[^\W_]+", text, flags=re.UNICODE)
        if len(word) > 2
    }


def _relevance_score(sentence, question):
    terms = _words(question)
    if not terms:
        return 0
    sentence_terms = _words(sentence)
    return len(terms & sentence_terms) / len(terms)


def _best_excerpt(text, question, max_length=700):
    candidates = [
        re.sub(r"\s+", " ", part).strip()
        for part in re.split(r"(?<=[.!?])\s+|\n+", text)
        if part.strip()
    ]
    if not candidates:
        return ""
    candidate = max(candidates, key=lambda item: _relevance_score(item, question))
    if len(candidate) <= max_length:
        return candidate
    shortened = candidate[:max_length].rsplit(" ", 1)[0].rstrip(" ,;:")
    return shortened + "…"


def _safe_http_url(value):
    if not value:
        return None
    parsed = re.match(r"^https?://", value, flags=re.IGNORECASE)
    return value if parsed else None


def search_web(question):
    results = DDGS().text(
        question,
        region="es-es",
        safesearch="moderate",
        max_results=5,
    )
    candidates = [
        result
        for result in results
        if result.get("body") and result.get("title") and _safe_http_url(result.get("href"))
    ]
    if not candidates:
        return Answer("No encontré resultados útiles. Prueba con otra pregunta.")

    best = max(
        candidates,
        key=lambda item: _relevance_score(item.get("body", ""), question),
    )
    answer_text = _best_excerpt(best["body"], question)
    if not answer_text:
        answer_text = "Encontré una fuente relacionada, pero no incluyó un resumen."
    return Answer(answer_text, best["title"][:500], best["href"][:2000])


def answer_from_pdf(upload, question):
    if not upload or not upload.filename:
        raise PDFQuestionError("Selecciona un archivo PDF.")
    if not upload.filename.lower().endswith(".pdf"):
        raise PDFQuestionError("El archivo debe tener extensión .pdf.")
    try:
        reader = PdfReader(upload.stream, strict=False)
        if reader.is_encrypted:
            raise PDFQuestionError("El PDF está protegido con contraseña; sube una copia desbloqueada.")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise PDFQuestionError(f"El PDF supera el máximo de {MAX_PDF_PAGES} páginas.")
        parts = []
        total_length = 0
        for page in reader.pages:
            text = page.extract_text() or ""
            if text:
                parts.append(text)
                total_length += len(text)
            if total_length >= MAX_PDF_TEXT:
                break
    except PdfReadError as error:
        raise PDFQuestionError("No pude leer ese archivo PDF.") from error
    except EOFError as error:
        raise PDFQuestionError("El PDF parece estar incompleto o dañado.") from error

    document_text = "\n".join(parts)
    excerpt = _best_excerpt(document_text, question)
    if not excerpt:
        raise PDFQuestionError("No pude extraer texto. Si es un PDF escaneado, necesitará OCR, que aún no está disponible.")
    filename = upload.filename.replace("\\", "/").split("/")[-1][:500]
    return Answer(excerpt, f"PDF: {filename}")
