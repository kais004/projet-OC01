"""Simule la carte ESP32 : envoie les mêmes requêtes qu'elle aux routes /api du serveur.

    python simulate_board.py                    signe de vie toutes les 2 s (Ctrl+C pour arrêter)
    python simulate_board.py --once             un seul signe de vie (affiche l'état reçu)
    python simulate_board.py --scan 3AF2910C    badge passé devant le lecteur
    python simulate_board.py --mouvement        le PIR voit un mouvement dans la pièce
    python simulate_board.py --presence         quelqu'un reste devant la porte (laser)

Le serveur doit être lancé (python app.py). Le jeton BOARD_TOKEN est lu dans le .env,
comme le fait le serveur. Adresse du serveur : SIMULATOR_URL dans le .env si vous
voulez en changer (par défaut http://127.0.0.1:5000).
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().with_name(".env"))

SERVER = (os.environ.get("SIMULATOR_URL", "").strip() or "http://127.0.0.1:5000").rstrip("/")
TOKEN = os.environ.get("BOARD_TOKEN", "").strip()
INTERVAL_SECONDS = 2  # comme la vraie carte


def call(method, path, body=None):
    """Envoie une requête à l'API. Renvoie (code HTTP, réponse JSON)."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{SERVER}{path}", data=data, method=method,
                                     headers={"X-Board-Token": TOKEN, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.load(error)
        except ValueError:
            return error.code, {}
    except OSError as error:
        sys.exit(f"Serveur injoignable ({SERVER}) : {error}\nLancez d'abord : python app.py")


def describe(state):
    if not state.get("ok"):
        return f"Erreur : {state.get('error', 'réponse inattendue')}"
    parts = ["activée" if state["alarm_active"] else "désactivée"]
    if state["alarm_ringing"]:
        wait = state["stop_available_in"]
        parts.append(f"SONNE ({state['ringing_reason']})"
                     + (f", arrêt possible dans {wait:.0f} s" if wait > 0 else ""))
    if state["enroll_mode"]:
        parts.append("mode enregistrement")
    return f"Alarme {', '.join(parts)}. Présence : {state['presence_limit_seconds']} s."


def main():
    if not TOKEN:
        sys.exit("BOARD_TOKEN manquant dans le .env (voir .env.example).")
    args = sys.argv[1:]

    if "--scan" in args:
        position = args.index("--scan")
        if position + 1 >= len(args):
            sys.exit("Indiquez l'UID du badge, par exemple : python simulate_board.py --scan 3AF2910C")
        code, reply = call("POST", "/api/badge", {"uid": args[position + 1]})
    elif "--mouvement" in args:
        code, reply = call("POST", "/api/intrusion", {"cause": "Mouvement détecté"})
    elif "--presence" in args:
        code, reply = call("POST", "/api/presence", {})
    elif "--once" in args:
        code, reply = call("GET", "/api/etat")
        print(describe(reply))
        return
    else:
        print(f"Simulation de la carte : signe de vie toutes les {INTERVAL_SECONDS} s. Ctrl+C pour arrêter.")
        try:
            while True:
                code, reply = call("GET", "/api/etat")
                print(f"{time.strftime('%H:%M:%S')}  {describe(reply)}")
                time.sleep(INTERVAL_SECONDS)
        except KeyboardInterrupt:
            print("\nArrêt : la carte apparaîtra déconnectée d'ici 30 secondes.")
        return

    if not reply.get("ok"):
        sys.exit(f"Refusé ({code}) : {reply.get('error', 'réponse inattendue')}")
    print(f"Résultat : {reply['result']} — {reply['message']}")
    print(describe(reply))


if __name__ == "__main__":
    main()
