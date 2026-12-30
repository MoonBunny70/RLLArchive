"""Configure outgoing mail locally. No credentials in shell history or logs."""
import os
import re
import tempfile
from getpass import getpass
from pathlib import Path
from smtplib import SMTPAuthenticationError, SMTPException
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.mail.backends.smtp import EmailBackend
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.http.request import validate_host
from dotenv import set_key


def save_env(path, values):
    original = path.read_bytes() if path.exists() else b""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(original)
    try:
        for key, value in values.items():
            set_key(temp, key, str(value))
        if path.exists() and path.read_bytes() != original:
            raise CommandError("Файл .env изменился. Повторите настройку.")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


class Command(BaseCommand):
    help = "Проверить SMTP и сохранить настройки в .env. Отправка письма только с --test."
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("--test", action="store_true", help="Отправить одно письмо на адрес отправителя")

    def handle(self, *args, **options):
        sender = input("Адрес почты отправителя: ").strip()
        try:
            validate_email(sender)
        except ValidationError:
            raise CommandError("Некорректный адрес отправителя.") from None
        host = input("SMTP-сервер провайдера: ").strip()
        port = input("Порт 465 (SSL) или 587 (STARTTLS) [587]: ").strip() or "587"
        if not re.fullmatch(r"[a-zA-Z0-9.-]+", host) or port not in {"465", "587"}:
            raise CommandError("Проверьте имя SMTP-сервера и порт.")
        login = input("Логин SMTP [адрес отправителя]: ").strip() or sender
        url = input("Адрес сайта для получателей [http://localhost:8000]: ").strip().rstrip("/") or "http://localhost:8000"
        try:
            target = urlsplit(url)
            valid = (target.scheme in ("https", "http") and target.hostname and target.port != 0
                     and not (target.username or target.password or target.path or target.query or target.fragment))
        except ValueError:
            valid = False
        if not valid or not validate_host(target.hostname, settings.ALLOWED_HOSTS):
            raise CommandError("Укажите URL сайта без пути. Имя сайта должно входить в ALLOWED_HOSTS.")
        password = getpass("Пароль приложения (скрытый ввод): ")
        if not password or any(ch in password for ch in ("\r", "\n", "${")):
            raise CommandError("Проверьте пароль приложения.")
        ssl = port == "465"
        backend = EmailBackend(host=host, port=int(port), username=login, password=password,
                               use_ssl=ssl, use_tls=not ssl, timeout=12)
        try:
            with backend:
                if options["test"]:
                    sent = EmailMessage("RLL Archive · проверка SMTP", "Проверка отправки приглашений.",
                                        sender, [sender], connection=backend).send()
                    if not sent:
                        raise CommandError("Сервер не принял письмо.")
        except SMTPAuthenticationError:
            raise CommandError("Сервер отклонил логин или пароль приложения.") from None
        except (SMTPException, OSError, UnicodeError) as exc:
            raise CommandError(f"Ошибка SMTP ({type(exc).__name__}). Проверьте сервер, порт и доступ к сети.") from None
        save_env(settings.BASE_DIR.parent / ".env", {
            "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
            "EMAIL_HOST": host, "EMAIL_PORT": port, "EMAIL_USE_SSL": ssl, "EMAIL_USE_TLS": not ssl,
            "EMAIL_HOST_USER": login, "EMAIL_HOST_PASSWORD": password,
            "DEFAULT_FROM_EMAIL": sender, "RLL_PUBLIC_URL": url,
        })
        if options["test"]:
            self.stdout.write("Сервер принял тестовое письмо. Проверьте входящие и спам.")
        self.stdout.write(self.style.SUCCESS("Настройки сохранены в .env. Перезапустите Django."))
