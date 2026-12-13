"""Envoie un email de test, pour vérifier la configuration du fichier .env.

    python test_email.py votre.adresse@exemple.fr

L'envoi se fait directement (sans thread) : le résultat ou l'erreur s'affiche ici.
"""
import sys

import emails
from validation import check_email


def main():
    if len(sys.argv) != 2:
        sys.exit("Utilisation : python test_email.py adresse@exemple.fr")
    to = sys.argv[1].strip()
    if check_email(to):
        sys.exit(f"Adresse non valide : {to}")

    config = emails.smtp_config()
    if config is None:
        missing = ", ".join(emails.missing_settings()) or "SMTP_PORT (doit être un nombre)"
        sys.exit(f"Fichier .env absent ou incomplet. À remplir : {missing}\n"
                 "Modèle : .env.example")

    when = emails.local_datetime_text()
    text = ("Ceci est un email de test de SafeRoom.\n\n"
            f"Date : {when}\n\n"
            "Si vous le recevez, l'envoi des emails fonctionne.")
    body = emails.render_html(
        emails.OLIVE_DARK, "Email de test",
        ["Ceci est un email de test de SafeRoom.",
         "Si vous le recevez, l'envoi des emails fonctionne."],
        [("Date", when), ("Serveur", f"{config['host']}:{config['port']}")],
    )
    message = emails.build_message(to, "Test SafeRoom", text, body, config["sender"])

    print(f"Envoi à {to} par {config['host']}:{config['port']} ({config['user']})…")
    try:
        failures = emails.send_now([message], config)
    except Exception as error:
        sys.exit(f"Échec : {emails.explain_error(error)}")
    if failures:
        sys.exit(f"Échec : {emails.explain_error(failures[0][1])}")
    print("Email envoyé. Vérifiez la boîte de réception (et les spams).")


if __name__ == "__main__":
    main()
