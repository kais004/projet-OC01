"""Emails envoyés aux utilisateurs, par SMTP (Gmail par défaut).

Configuration dans le fichier .env (modèle : .env.example).
- .env complet : l'email est envoyé dans un thread séparé. La réponse de l'app
  n'attend pas l'envoi, et une erreur (mot de passe refusé, pas d'internet…)
  est seulement écrite dans le terminal du serveur.
- .env absent ou incomplet : rien n'est envoyé, l'email est écrit dans le terminal.

Ces fonctions sont appelées après l'enregistrement dans la base :
si l'envoi échoue, l'entrée ou l'alerte restent enregistrées.
"""
import html
import logging
import os
import smtplib
import ssl
import threading
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

from dotenv import load_dotenv
from flask import current_app, has_app_context, has_request_context, request

import database

# Chemin absolu : le fichier .env est trouvé quel que soit le dossier de lancement
load_dotenv(Path(__file__).resolve().with_name(".env"))

REQUIRED_SETTINGS = ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD")
SMTP_TIMEOUT = 20  # secondes

ENTRY_METHODS = {"app": "Application (code PIN)", "badge": "Badge RFID"}

# Couleurs du thème (les emails n'ont pas accès à login.css)
OLIVE_DARK = "#5C6E31"
RED = "#A3291F"
GREEN = "#2E7D32"
TEXT = "#2A3118"
TEXT_SOFT = "#5D6549"
BACKGROUND = "#F4F6EC"

DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
          "août", "septembre", "octobre", "novembre", "décembre"]


# ---------- Configuration ----------

def missing_settings():
    """Noms des réglages obligatoires absents du .env."""
    return [name for name in REQUIRED_SETTINGS if not os.environ.get(name, "").strip()]


def smtp_config():
    """Réglages SMTP, ou None si le .env est absent ou incomplet."""
    if missing_settings():
        return None
    try:
        port = int(os.environ["SMTP_PORT"])
    except ValueError:
        return None
    user = os.environ["SMTP_USER"].strip()
    return {
        "host": os.environ["SMTP_HOST"].strip(),
        "port": port,
        "user": user,
        # Gmail affiche le mot de passe d'application par groupes : « abcd efgh ijkl mnop »
        "password": os.environ["SMTP_PASSWORD"].replace(" ", ""),
        "sender": os.environ.get("SMTP_FROM", "").strip() or user,
    }


def _logger():
    return current_app.logger if has_app_context() else logging.getLogger("emails")


def app_url(path="/home"):
    """Adresse complète d'une page de l'app, pour les liens des emails.
    Base : APP_URL du .env, sinon l'adresse utilisée dans le navigateur."""
    base = os.environ.get("APP_URL", "").strip()
    if not base:
        base = request.url_root if has_request_context() else "http://127.0.0.1:5000/"
    return base.rstrip("/") + path


# ---------- Mise en forme ----------

def local_datetime_text(moment=None):
    """Ex. : « samedi 13 décembre 2026 à 14:55 », à l'heure locale du serveur."""
    moment = (moment or datetime.now()).astimezone()
    return (f"{DAYS[moment.weekday()]} {moment.day} {MONTHS[moment.month - 1]} "
            f"{moment.year} à {moment:%H:%M}")


def render_html(accent, title, paragraphs, rows, extra_html=""):
    """Email HTML simple. Styles en ligne : beaucoup de messageries ignorent les <style>."""
    esc = html.escape
    paragraphs_html = "".join(
        f'<p style="margin:0 0 12px;line-height:1.5">{esc(text)}</p>' for text in paragraphs
    )
    rows_html = "".join(
        f'<tr><td style="padding:8px 0;color:{TEXT_SOFT};width:40%;vertical-align:top">{esc(label)}</td>'
        f'<td style="padding:8px 0;font-weight:600">{esc(value)}</td></tr>'
        for label, value in rows
    )
    return f"""<!DOCTYPE html>
<html lang="fr">
<body style="margin:0;padding:24px 12px;background:{BACKGROUND};font-family:'Segoe UI',Roboto,Arial,sans-serif;color:{TEXT}">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"
           style="max-width:480px;background:#FFFFFF;border-radius:16px;overflow:hidden">
      <tr><td style="background:{accent};padding:18px 24px;color:#FFFFFF;font-size:18px;font-weight:700">SafeRoom</td></tr>
      <tr><td style="padding:24px">
        <h1 style="margin:0 0 16px;font-size:22px;color:{accent}">{esc(title)}</h1>
        {paragraphs_html}
        {rows_html and f'''<table role="presentation" width="100%" cellpadding="0" cellspacing="0"
               style="margin:8px 0 20px;border-top:1px solid #ECEFE3;border-bottom:1px solid #ECEFE3">{rows_html}</table>'''}
        {extra_html}
      </td></tr>
    </table>
    <p style="margin:16px 0 0;font-size:12px;color:{TEXT_SOFT}">Email automatique de votre système d'alarme SafeRoom.</p>
  </td></tr></table>
</body>
</html>"""


def build_message(to, subject, text, html_body, sender):
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = to
    message.set_content(text)  # version texte, pour les messageries sans HTML
    message.add_alternative(html_body, subtype="html")
    return message


# ---------- Envoi ----------

def send_now(messages, config):
    """Envoie les messages par une seule connexion SMTP, sans thread.

    Lève une exception si la connexion ou l'identification échoue.
    Renvoie la liste des (destinataire, erreur) pour les messages refusés un par un."""
    context = ssl.create_default_context()
    if config["port"] == 465:  # SSL direct ; 587 (Gmail) : STARTTLS
        server = smtplib.SMTP_SSL(config["host"], config["port"], timeout=SMTP_TIMEOUT, context=context)
    else:
        server = smtplib.SMTP(config["host"], config["port"], timeout=SMTP_TIMEOUT)

    failures = []
    with server:
        if config["port"] != 465:
            server.starttls(context=context)
        server.login(config["user"], config["password"])
        for message in messages:
            try:
                server.send_message(message)
            except (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError,
                    smtplib.SMTPSenderRefused) as error:
                failures.append((message["To"], error))
    return failures


def explain_error(error):
    # Ordre important : en Python, les erreurs SMTP sont aussi des OSError
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return ("identifiants refusés : vérifiez SMTP_USER et SMTP_PASSWORD "
                "(mot de passe d'application Gmail, pas le mot de passe du compte)")
    if isinstance(error, smtplib.SMTPServerDisconnected):
        # Gmail coupe parfois la connexion au lieu de refuser les identifiants
        return ("connexion coupée par le serveur, souvent à cause d'identifiants refusés : "
                "vérifiez SMTP_USER et SMTP_PASSWORD, puis la connexion internet")
    if isinstance(error, smtplib.SMTPException):
        return f"le serveur a refusé l'envoi ({error})"
    if isinstance(error, OSError):
        return f"serveur injoignable ({error}) : vérifiez la connexion internet, SMTP_HOST et SMTP_PORT"
    return str(error)


def _deliver(emails, what):
    """emails : liste de (destinataire, sujet, texte, html). what : nom pour le terminal."""
    logger = _logger()  # récupéré ici : le thread n'a pas accès à current_app
    config = smtp_config()

    if config is None:
        missing = ", ".join(missing_settings()) or "SMTP_PORT doit être un nombre"
        for to, subject, text, _ in emails:
            logger.warning("Email non envoyé, .env incomplet (%s).\nÀ : %s\nSujet : %s\n%s",
                           missing, to, subject, text)
        return

    messages = [build_message(to, subject, text, body, config["sender"])
                for to, subject, text, body in emails]

    def worker():
        try:
            failures = send_now(messages, config)
        except Exception as error:  # le thread ne doit jamais faire planter l'app
            logger.error("Échec de l'envoi de l'email (%s) : %s", what, explain_error(error))
            return
        for to, error in failures:
            logger.error("Email (%s) refusé pour %s : %s", what, to, explain_error(error))
        sent = len(messages) - len(failures)
        if sent:
            logger.info("Email envoyé (%s) : %d destinataire(s).", what, sent)

    threading.Thread(target=worker, name=f"email {what}", daemon=True).start()


# ---------- Emails de l'application ----------

def send_entry_confirmation(user, method):
    """Email « Entrée confirmée » à l'utilisateur qui vient d'entrer.

    user   : ligne de la table users (au moins id).
    method : "app" (entrée sans badge, code PIN) ou "badge" (scan RFID).
    """
    row = database.get_db().execute(
        "SELECT name, email FROM users WHERE id = ?", (user["id"],)
    ).fetchone()
    if row is None:
        return

    when = local_datetime_text()
    how = ENTRY_METHODS.get(method, method)
    text = (f"Bonjour {row['name']},\n\n"
            "Votre entrée dans la pièce a été confirmée.\n\n"
            f"Date : {when}\n"
            f"Moyen d'entrée : {how}\n\n"
            "Alarme désactivée.\n\n"
            "— SafeRoom")
    body = render_html(
        OLIVE_DARK, "Entrée confirmée",
        [f"Bonjour {row['name']},", "Votre entrée dans la pièce a été confirmée."],
        [("Date", when), ("Moyen d'entrée", how)],
        f'<p style="margin:0;padding:12px 16px;border-radius:12px;background:#EAF5EA;'
        f'color:{GREEN};font-weight:700">Alarme désactivée</p>',
    )
    _deliver([(row["email"], "Entrée confirmée", text, body)], "confirmation d'entrée")


def send_intrusion_alert(user, reason):
    """Email « Alerte intrusion » à tous les utilisateurs inscrits.

    user   : compte concerné (ligne de la table users), ou None. Il n'est pas
             utilisé pour choisir les destinataires : tout le monde est prévenu.
    reason : cause de l'alerte, par ex. « 5 codes PIN incorrects ».
    """
    rows = database.get_db().execute("SELECT name, email FROM users ORDER BY id").fetchall()
    when = local_datetime_text()
    link = app_url("/alerte")
    subject = "🚨 Alerte intrusion"

    emails = []
    for row in rows:  # un email par personne : les adresses des autres restent privées
        text = (f"Bonjour {row['name']},\n\n"
                "L'alarme de la pièce s'est déclenchée.\n\n"
                f"Date : {when}\n"
                f"Cause : {reason}\n\n"
                f"Ouvrir l'application : {link}\n\n"
                "— SafeRoom")
        body = render_html(
            RED, "Alerte intrusion",
            [f"Bonjour {row['name']},", "L'alarme de la pièce s'est déclenchée."],
            [("Date", when), ("Cause", reason)],
            f'<a href="{html.escape(link)}" style="display:inline-block;padding:12px 20px;'
            f'border-radius:12px;background:{RED};color:#FFFFFF;font-weight:700;'
            f'text-decoration:none">Ouvrir l\'application</a>',
        )
        emails.append((row["email"], subject, text, body))

    if emails:
        _deliver(emails, "alerte intrusion")


def send_password_reset(user, token):
    """Email « Réinitialisation de votre mot de passe », avec le lien qui contient le jeton.

    user  : ligne de la table users (name, email).
    token : jeton en clair. Il n'est écrit nulle part ailleurs que dans cet email,
            sauf si le .env est incomplet : l'email (et donc le lien) s'affiche
            alors dans le terminal, pour pouvoir tester.
    """
    link = app_url(f"/reset-password/{token}")
    notice = ("Ce lien expire dans 30 minutes. Si vous n'êtes pas à l'origine "
              "de cette demande, ignorez cet email.")
    text = (f"Bonjour {user['name']},\n\n"
            "Vous avez demandé à réinitialiser le mot de passe de votre compte SafeRoom.\n\n"
            f"Choisir un nouveau mot de passe : {link}\n\n"
            f"{notice}\n\n"
            "— SafeRoom")
    body = render_html(
        OLIVE_DARK, "Réinitialisation du mot de passe",
        [f"Bonjour {user['name']},",
         "Vous avez demandé à réinitialiser le mot de passe de votre compte SafeRoom."],
        [],
        f'<p style="margin:8px 0 20px"><a href="{html.escape(link)}" style="display:inline-block;'
        f'padding:12px 20px;border-radius:12px;background:{OLIVE_DARK};color:#FFFFFF;'
        f'font-weight:700;text-decoration:none">Choisir un nouveau mot de passe</a></p>'
        f'<p style="margin:0;color:{TEXT_SOFT};font-size:14px;line-height:1.5">{html.escape(notice)}</p>',
    )
    _deliver([(user["email"], "Réinitialisation de votre mot de passe", text, body)],
             "réinitialisation du mot de passe")
