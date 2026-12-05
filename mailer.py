"""Реальная отправка электронной почты.

Способы (выбирается в «Баптаулар» или через переменные окружения):

0. **Gmail** (по умолчанию, полностью бесплатно) — обычный Google-аккаунт и
   «пароль приложения» (16 букв). Сервер smtp.gmail.com:587 подставляется сам.
   Переменные окружения: INFRAWATCH_GMAIL и INFRAWATCH_GMAIL_APP_PASSWORD.
1. **Brevo API** (бесплатно, 300 писем в день) — HTTPS-запрос к
   https://api.brevo.com/v3/smtp/email. Нужны API-ключ и подтверждённый в Brevo
   адрес отправителя. Сторонние библиотеки не нужны (urllib).
2. **SMTP** — любой почтовый сервер, например Gmail с «паролем приложения»
   (smtp.gmail.com, порт 587).

Ключ можно не хранить в базе, а задать переменными окружения:
INFRAWATCH_BREVO_KEY и INFRAWATCH_MAIL_SENDER — они важнее настроек в базе.
"""
import base64
import json
import os
import re
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
BREVO_URL = "https://api.brevo.com/v3/smtp/email"
SENDER_NAME = "InfraWatch AI 360"

# Ключи настроек почты в таблице settings
MAIL_KEYS = ["mail_provider", "brevo_api_key", "smtp_host", "smtp_port", "smtp_user",
             "smtp_password", "smtp_sender", "smtp_tls"]
PROVIDERS = {"gmail": "Gmail (толық тегін)", "brevo": "Brevo API",
             "smtp": "Басқа SMTP сервері"}
GMAIL_HOST, GMAIL_PORT = "smtp.gmail.com", 587

# Для автотестов: функция (to, subject, body, attachments) вместо реальной отправки
TEST_TRANSPORT = None


def _ssl_context():
    """HTTPS/TLS с корневыми сертификатами certifi (на macOS у python.org их нет)."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


class MailError(ValueError):
    """Письмо не удалось отправить (понятный текст для пользователя)."""


def valid_email(address: str) -> bool:
    address = (address or "").strip()
    return bool(EMAIL_RE.match(address)) and len(address) <= 254


def effective_config(config: dict) -> dict:
    """Настройки из базы с учётом переменных окружения."""
    config = dict(config)
    if os.environ.get("INFRAWATCH_GMAIL") and os.environ.get("INFRAWATCH_GMAIL_APP_PASSWORD"):
        config.update(mail_provider="gmail", smtp_sender=os.environ["INFRAWATCH_GMAIL"],
                      smtp_password=os.environ["INFRAWATCH_GMAIL_APP_PASSWORD"])
    if os.environ.get("INFRAWATCH_BREVO_KEY"):
        config["mail_provider"] = "brevo"
        config["brevo_api_key"] = os.environ["INFRAWATCH_BREVO_KEY"]
    if os.environ.get("INFRAWATCH_MAIL_SENDER"):
        config["smtp_sender"] = os.environ["INFRAWATCH_MAIL_SENDER"]
    if config.get("mail_provider") == "gmail":
        # Gmail: сервер и порт известны, логин = адрес Gmail, пробелы в пароле не важны
        config.update(smtp_host=GMAIL_HOST, smtp_port=str(GMAIL_PORT), smtp_tls="1",
                      smtp_user=(config.get("smtp_sender") or "").strip(),
                      smtp_password=(config.get("smtp_password") or "").replace(" ", ""))
    return config


def is_configured(config: dict) -> bool:
    if TEST_TRANSPORT is not None:
        return True
    config = effective_config(config)
    if config.get("mail_provider") == "brevo":
        return bool(config.get("brevo_api_key")) and valid_email(config.get("smtp_sender", ""))
    if config.get("mail_provider") == "gmail":
        return valid_email(config.get("smtp_sender", "")) and bool(config.get("smtp_password"))
    return bool(config.get("smtp_host"))


def _attachment_type(name):
    lower = name.lower()
    if lower.endswith(".pdf"):
        return "application", "pdf"
    if lower.endswith(".xlsx"):
        return "application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return "application", "octet-stream"


def _send_brevo(config, to, subject, body, attachments):
    payload = {
        "sender": {"name": SENDER_NAME, "email": config["smtp_sender"].strip()},
        "to": [{"email": to}],
        "subject": subject,
        "textContent": body,
    }
    if attachments:
        payload["attachment"] = [
            {"name": os.path.basename(p), "content": base64.b64encode(open(p, "rb").read()).decode()}
            for p in attachments]
    request = urllib.request.Request(
        BREVO_URL, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"api-key": config["brevo_api_key"].strip(), "accept": "application/json",
                 "content-type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20, context=_ssl_context()) as response:
            if response.status >= 300:
                raise MailError(f"Brevo қатесі: HTTP {response.status}")
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read().decode("utf-8")).get("message", "")
        except (ValueError, OSError):
            detail = ""
        if error.code == 401:
            detail = "API кілті қате немесе белсендірілмеген. " + detail
        raise MailError(f"Brevo хатты қабылдамады (HTTP {error.code}): {detail}") from error
    except (urllib.error.URLError, OSError) as error:
        raise MailError(f"Интернетке немесе Brevo серверіне қосылу мүмкін болмады: {error}") from error


def _send_smtp(config, to, subject, body, attachments):
    sender = (config.get("smtp_sender") or config.get("smtp_user") or "").strip()
    msg = EmailMessage()
    msg["From"] = formataddr((SENDER_NAME, sender))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1] or "infrawatch.local")
    msg.set_content(body)
    for path in attachments:
        maintype, subtype = _attachment_type(path)
        with open(path, "rb") as file:
            msg.add_attachment(file.read(), maintype=maintype, subtype=subtype,
                               filename=os.path.basename(path))
    try:
        host = config["smtp_host"].strip()
        port = int(config.get("smtp_port") or 587)
        context = _ssl_context()
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
            if str(config.get("smtp_tls", "1")) != "0":
                server.starttls(context=context)
        with server:
            if config.get("smtp_user"):
                try:
                    server.login(config["smtp_user"], config.get("smtp_password", ""))
                except smtplib.SMTPServerDisconnected as error:
                    # Gmail обрывает соединение при неверном адресе или пароле
                    raise smtplib.SMTPAuthenticationError(535, b"disconnected on login") from error
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError as error:
        raise MailError("Пошта логині немесе құпиясөзі қате. Gmail үшін кәдімгі құпиясөз "
                        "емес, 16 әріптен тұратын «қолданба құпиясөзі» керек "
                        "(myaccount.google.com/apppasswords).") from error
    except (OSError, smtplib.SMTPException, ValueError) as error:
        raise MailError(f"Хат жіберілмеді: {error}") from error


def send_mail(config: dict, to, subject, body, attachments=()):
    """Отправляет письмо через выбранный сервис. Ошибка — MailError."""
    to = (to or "").strip()
    if not valid_email(to):
        raise MailError("Электрондық пошта мекенжайы қате.")
    if TEST_TRANSPORT is not None:
        TEST_TRANSPORT(to, subject, body, list(attachments))
        return to
    config = effective_config(config)
    if not is_configured(config):
        raise MailError("Пошта бапталмаған. Суперадмин «Баптаулар» бөлімінде Gmail поштасын "
                        "және қолданба құпиясөзін енгізуі керек.")
    if config.get("mail_provider") == "brevo":
        _send_brevo(config, to, subject, body, attachments)
    else:
        _send_smtp(config, to, subject, body, attachments)
    return to
