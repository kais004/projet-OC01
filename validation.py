"""Règles de saisie, identiques à celles de static/login.js.

Le serveur refait tous les contrôles : ceux du navigateur peuvent être contournés.
Chaque fonction renvoie un message d'erreur, ou '' si la valeur est correcte.
Les valeurs doivent déjà être débarrassées des espaces au début et à la fin.
"""
import re
import unicodedata

# Format accepté par le navigateur pour <input type="email">
EMAIL_BROWSER = re.compile(
    r"[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+"
    r"@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*"
)
# Règle ajoutée par login.js : un point après le @ (le navigateur accepte « nom@exemple »)
EMAIL_WITH_DOT = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]{2,}")


def _kind(char):
    """Première lettre de la catégorie Unicode : L = lettre, M = accent, N = chiffre…"""
    return unicodedata.category(char)[0]


def check_name(value):
    if not value:
        return "Saisissez votre nom."
    allowed = all(_kind(c) in "LM" or c in " -" for c in value)
    if not allowed or not any(_kind(c) == "L" for c in value):
        return "Lettres, espaces et tirets uniquement."
    if len(value) < 2:
        return "Le nom doit avoir au moins 2 caractères."
    if len(value) > 50:
        return "Le nom ne doit pas dépasser 50 caractères."
    return ""


def check_email(value):
    if not value:
        return "Saisissez votre email."
    if not (EMAIL_BROWSER.fullmatch(value) and EMAIL_WITH_DOT.fullmatch(value)):
        return "Email non valide. Exemple : nom@exemple.com"
    return ""


def check_login_password(value):
    return "" if value else "Saisissez votre mot de passe."


def check_new_password(value):
    if not value:
        return "Choisissez un mot de passe."
    if len(value) < 8:
        return "Utilisez au moins 8 caractères."
    if not any(unicodedata.category(c) == "Lu" for c in value):
        return "Ajoutez au moins 1 majuscule."
    if not any(unicodedata.category(c) == "Ll" for c in value):
        return "Ajoutez au moins 1 minuscule."
    if not any(c in "0123456789" for c in value):
        return "Ajoutez au moins 1 chiffre."
    if not any(_kind(c) not in "LMN" and not c.isspace() for c in value):
        return "Ajoutez au moins 1 caractère spécial."
    return ""


def check_pin(value):
    if not value:
        return "Choisissez un code PIN."
    if not re.fullmatch(r"[0-9]{4}", value):
        return "Le code PIN doit avoir 4 chiffres."
    return ""
