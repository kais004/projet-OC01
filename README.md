# SafeRoom — système d'alarme pour une pièce

Une carte **ESP32** (badge RFID, détecteur de mouvement, capteur laser, écran, buzzer) reliée par WiFi à une **application web** (Python Flask + SQLite).

- Le **badge** active ou désactive l'alarme. Sans badge, on entre avec un **code PIN** depuis l'app.
- Un **mouvement dans la pièce**, alarme activée, déclenche la sirène, un email et une alerte dans l'app.
- Après l'activation par badge, un **délai de sortie de 20 secondes** laisse le temps de quitter la pièce.
- Une **présence prolongée devant la porte**, alarme activée, est signalée dans l'app (bandeau orange et notification).
- L'alarme déclenchée sonne **au moins 5 secondes**, puis s'arrête avec le badge ou le PIN.

Ce guide part de zéro : installer l'app, la configurer, monter la carte, puis tout tester.

---

## Sommaire

1. [Installer et lancer l'application](#1-installer-et-lancer-lapplication)
2. [Créer le fichier .env](#2-créer-le-fichier-env)
3. [Créer code_arduino/config.h](#3-créer-code_arduinoconfigh)
4. [Câbler l'ESP32](#4-câbler-lesp32)
5. [Bibliothèques Arduino et téléversement](#5-bibliothèques-arduino-et-téléversement)
6. [Tester](#6-tester)
7. [Problèmes courants](#7-problèmes-courants)
8. [Prompt pour l'assistant IA (Copilot)](#prompt-pour-lassistant-ia-copilot)

Les commandes sont écrites pour **Windows (PowerShell)**, à lancer dans le dossier du projet.

---

## 1. Installer et lancer l'application

### Prérequis
- **Python 3.10 ou plus récent** : https://www.python.org/downloads/. À l'installation, cochez **« Add python.exe to PATH »**.
- **Git**, pour récupérer le projet.
- **Arduino IDE 2**, pour la carte (voir [section 5](#5-bibliothèques-arduino-et-téléversement)).

### Étapes

```powershell
# 1. Récupérer le projet
git clone <adresse-du-dépôt-GitHub>
cd <dossier-du-projet>

# 2. Créer l'environnement Python du projet (une seule fois)
python -m venv .venv

# 3. L'activer (à refaire dans chaque nouveau terminal)
.\.venv\Scripts\activate

# 4. Installer les dépendances (Flask, python-dotenv)
pip install -r requirements.txt
```

Avant de lancer l'app, créez le fichier `.env` ([section 2](#2-créer-le-fichier-env)). Puis :

```powershell
python app.py
```

Ouvrez **http://127.0.0.1:5000** et **créez un compte** (« S'inscrire »). Le code PIN à 4 chiffres choisi à l'inscription sert à entrer sans badge et à arrêter l'alarme.

La base de données (`instance/alarme.db`) se crée toute seule au premier lancement.

---

## 2. Créer le fichier .env

Le fichier `.env` contient les mots de passe et les réglages de **votre** PC. Il n'est **pas** sur GitHub (il est exclu par `.gitignore`) : chacun crée le sien.

```powershell
Copy-Item .env.example .env
```

Ouvrez `.env` et remplissez-le :

| Réglage | Quoi mettre |
|---|---|
| `SMTP_HOST`, `SMTP_PORT` | Laisser `smtp.gmail.com` et `587` |
| `SMTP_USER` | Votre adresse Gmail |
| `SMTP_PASSWORD` | Le **mot de passe d'application** Gmail (voir ci-dessous), pas votre mot de passe habituel |
| `SMTP_FROM` | Par exemple `"SafeRoom <votre.adresse@gmail.com>"` |
| `BOARD_TOKEN` | Le jeton partagé avec la carte (voir ci-dessous) |
| `APP_HOST` | `0.0.0.0` pour que la carte joigne le serveur par le WiFi |
| `APP_URL` | Facultatif : adresse mise dans les liens des emails, par exemple `http://192.168.1.30:5000` |

### Mot de passe d'application Gmail
1. Activez la **validation en deux étapes** de votre compte Google : https://myaccount.google.com/security
2. Allez sur https://myaccount.google.com/apppasswords, donnez un nom (« SafeRoom »), puis **Créer**.
3. Copiez les 16 lettres affichées dans `SMTP_PASSWORD`. Google ne les montre qu'une fois. Les espaces sont acceptés.

Les comptes scolaires ou d'entreprise bloquent parfois cette option : utilisez alors un Gmail personnel.

Pour vérifier :
```powershell
python test_email.py votre.adresse@gmail.com
```
Ce script affiche « Email envoyé », ou la cause de l'erreur.

**Sans email configuré**, l'app fonctionne quand même : les emails (et les liens de réinitialisation du mot de passe) s'affichent dans le terminal du serveur.

### Jeton de la carte (BOARD_TOKEN)
La carte prouve son identité au serveur avec ce jeton. Sans lui, n'importe qui sur le WiFi pourrait désarmer l'alarme. Créez-en un :
```powershell
python -c "import secrets; print(secrets.token_hex(16))"
```
Collez le résultat dans `BOARD_TOKEN=` : il servira aussi dans `config.h`.

### APP_HOST
- `APP_HOST=0.0.0.0` : le serveur est joignable depuis le WiFi (la carte, un téléphone). Pour votre sécurité, le **mode debug et le rechargement automatique sont alors coupés** : redémarrez le serveur après chaque modification du code.
- Ligne absente : le serveur n'est joignable que depuis votre PC. C'est pratique pour coder, mais la carte ne pourra pas le joindre.

**Après chaque modification de `.env`, redémarrez le serveur** (`Ctrl + C`, puis `python app.py`).

---

## 3. Créer code_arduino/config.h

Comme `.env`, ce fichier est propre à votre installation et n'est pas sur GitHub.

```powershell
Copy-Item code_arduino\config.example.h code_arduino\config.h
```

Remplissez `code_arduino/config.h` :

```cpp
#define WIFI_SSID      "NomDuWiFi"           // réseau 2,4 GHz (l'ESP32 ne capte pas le 5 GHz)
#define WIFI_PASSWORD  "MotDePasseWiFi"
#define SERVER_URL     "http://192.168.1.30:5000"   // IP de VOTRE PC, port 5000
#define BOARD_TOKEN    "le-même-jeton-que-dans-.env"
```

**Trouver l'IP de votre PC :** lancez `ipconfig` et prenez l'**« Adresse IPv4 »** de la section **« Carte réseau sans fil Wi-Fi »**. N'utilisez pas celle d'une carte virtuelle (« Connexion au réseau local* », VirtualBox, VPN…) ni d'une carte Ethernet. Le PC et la carte doivent être sur le **même WiFi**.

---

## 4. Câbler l'ESP32

Broches utilisées par le code (`code_arduino/code_arduino.ino`, section 1) :

| Composant | Broche du composant | Broche ESP32 |
|---|---|---|
| **Écran OLED SSD1306** (I2C, adresse 0x3C) | VCC | 3V3 |
| | GND | GND |
| | SDA | GPIO 21 |
| | SCL | GPIO 22 |
| **Laser VL53L0X** (I2C, mêmes fils que l'OLED) | VIN | 3V3 |
| | GND | GND |
| | SDA | GPIO 21 |
| | SCL | GPIO 22 |
| **Lecteur RFID RC522** (SPI) | 3.3V | 3V3 ⚠️ **jamais 5 V** |
| | GND | GND |
| | SDA (SS) | GPIO 5 |
| | SCK | GPIO 18 |
| | MOSI | GPIO 23 |
| | MISO | GPIO 19 |
| | RST | GPIO 4 |
| | IRQ | non branché |
| **Détecteur de mouvement PIR** (HC-SR501) | VCC | 5V (ou VIN) |
| | GND | GND |
| | OUT | GPIO 13 |
| **Buzzer passif** | + | GPIO 27 |
| | − | GND |

```
                 ┌──────────────────────┐
     OLED + VL53L0X ── SDA ──┤ GPIO 21             │
     OLED + VL53L0X ── SCL ──┤ GPIO 22             │
     RC522 SDA (SS) ─────────┤ GPIO 5              │
     RC522 SCK ──────────────┤ GPIO 18     ESP32   │
     RC522 MOSI ─────────────┤ GPIO 23             │
     RC522 MISO ─────────────┤ GPIO 19             │
     RC522 RST ──────────────┤ GPIO 4              │
     PIR OUT ────────────────┤ GPIO 13             │
     Buzzer + ───────────────┤ GPIO 27             │
     OLED, VL53L0X, RC522 ───┤ 3V3                 │
     PIR VCC ────────────────┤ 5V / VIN            │
     Tous les GND ───────────┤ GND                 │
                 └──────────────────────┘
```

Où placer les capteurs :
- **Le laser VL53L0X** regarde **devant la porte, côté extérieur**. Il ne surveille que lorsque **l'alarme est activée**. Quelqu'un à moins de **50 cm** (`SEUIL_DISTANCE_MM`) plus longtemps que la durée réglée dans l'app (Paramètres, 30 s par défaut) est signalé comme présence suspecte. Il ne déclenche jamais d'intrusion.
- **Le PIR** est **dans la pièce**. Un mouvement, alarme activée, déclenche une intrusion. Le HC-SR501 a deux potentiomètres (sensibilité, durée) et met environ 1 minute à se stabiliser après la mise sous tension.
- **Délai de sortie :** pendant les **20 secondes** qui suivent l'activation par badge, le PIR et le laser sont ignorés, pour laisser le temps de sortir. L'écran affiche un compte à rebours et le buzzer fait un bip court chaque seconde (`DELAI_SORTIE_MS` dans le code).
- **Le buzzer doit être passif**, pour jouer les bips et la sirène à deux tons. Un buzzer actif sonne, mais toujours sur la même note.

---

## 5. Bibliothèques Arduino et téléversement

### Carte ESP32 dans l'IDE
1. **Fichier → Préférences → URL de gestionnaire de cartes supplémentaires** : ajoutez
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
2. **Outils → Carte → Gestionnaire de cartes** : installez **« esp32 » par Espressif Systems**.
3. **Outils → Carte** : choisissez **« ESP32 Dev Module »**.

### Bibliothèques
**Croquis → Inclure une bibliothèque → Gérer les bibliothèques**, puis installez :

| Bibliothèque | Rôle |
|---|---|
| **Adafruit SSD1306** | écran OLED (installe aussi Adafruit BusIO si l'IDE le propose) |
| **Adafruit GFX Library** | dessin sur l'écran |
| **Adafruit_VL53L0X** | capteur laser |
| **MFRC522** (GithubCommunity) | lecteur de badge |
| **ArduinoJson** (Benoit Blanchon), **version 7** | lecture des réponses du serveur |

`WiFi` et `HTTPClient` sont déjà fournis avec la carte ESP32.

### Téléverser
1. Ouvrez `code_arduino/code_arduino.ino` dans l'IDE. `config.h` doit être dans le même dossier.
2. Branchez l'ESP32 en USB. Dans **Outils → Port**, choisissez le port COM qui apparaît. Si aucun n'apparaît, installez le pilote USB de votre carte (CP210x ou CH340, selon la puce écrite près du port USB).
3. Cliquez sur **Téléverser** (la flèche →). Si l'IDE affiche « Failed to connect », maintenez le bouton **BOOT** de l'ESP32 au début du téléversement.
4. Ouvrez **Outils → Moniteur série** à **115200 bauds**. Vous devez voir « WiFi connecte, IP de la carte : … », puis « Systeme pret ! ».

---

## 6. Tester

**Avant tout test**, le serveur doit être lancé (`python app.py`), vous devez avoir un compte, et le `.env` doit contenir `BOARD_TOKEN` (et `APP_HOST=0.0.0.0` pour la vraie carte).

### A. Sans la carte : avec simulate_board.py

`simulate_board.py` envoie au serveur **exactement les mêmes requêtes que la carte**. Ouvrez un **second terminal** (avec `.\.venv\Scripts\activate`) :

| Commande | Ce qu'elle simule |
|---|---|
| `python simulate_board.py` | la carte allumée : un signe de vie toutes les 2 s (`Ctrl + C` pour arrêter) |
| `python simulate_board.py --once` | un seul signe de vie, et affiche l'état reçu |
| `python simulate_board.py --scan 3AF2910C` | un badge passé devant le lecteur |
| `python simulate_board.py --mouvement` | le PIR voit un mouvement dans la pièce |
| `python simulate_board.py --presence` | quelqu'un reste devant la porte |

Scénario conseillé, avec l'app ouverte sur http://127.0.0.1:5000 :

1. Lancez `python simulate_board.py`. L'accueil affiche **« Carte connectée »**.
2. **Associer un badge :** dans l'app, **Paramètres → Associer un badge**, puis saisissez le PIN. Pendant les 30 s, dans le second terminal :
   `python simulate_board.py --scan 3AF2910C` (un nouveau terminal, ou arrêtez la simulation avec `Ctrl + C`). L'app affiche « Badge associé ✓ ».
3. **Le badge désactive puis active :** relancez `--scan 3AF2910C`. L'alarme est désactivée, la porte simulée s'ouvre 10 s, et vous recevez l'email « Entrée confirmée ». Relancez : l'alarme est activée.
4. **Intrusion :** alarme activée, lancez `--mouvement`. L'accueil ouvre l'écran **Alerte intrusion**, un email d'alerte part, et l'historique affiche l'intrusion en rouge.
5. **Règle des 5 secondes :** dans les 5 s, `--scan 3AF2910C` répond « wait », et le bouton « Arrêter l'alarme » de l'app est grisé avec un compte à rebours. Après 5 s, le badge **ou** le PIN dans l'app arrête l'alarme.
6. **Présence :** alarme activée, lancez `--presence`. Un **bandeau orange** « Présence suspecte devant la porte (14:05) » apparaît sur tous les écrans de l'app (en 5 s au plus), avec une notification du navigateur si vous les avez activées dans les Paramètres. Il disparaît au bout de 2 minutes, ou avec sa croix. La présence est aussi en orange dans l'Historique. Alarme désactivée, `--presence` est ignorée, comme le laser de la carte.

Le délai de sortie de 20 s n'existe que sur la vraie carte : avec le simulateur, `--mouvement` déclenche l'alarme tout de suite.

Pour remplir l'historique d'exemples : `python seed_events.py`. Pour les retirer : `python seed_events.py --supprimer`.

### B. Avec la vraie carte

L'écran OLED affiche successivement **« WiFi... »**, puis **« SYSTEME ARME »** ou **« SYSTEME DESARME »**, et l'accueil de l'app passe à **« Carte connectée »**.

1. **Associer votre badge :** **Paramètres → Associer un badge**, PIN, puis passez le badge dans les 30 s. L'OLED affiche « BADGE ASSOCIE » avec deux bips, et l'app « Badge associé ✓ ».
2. **Badge :** passez-le, alarme activée. Un bip, l'OLED affiche « ACCES AUTORISE », et l'app passe à « Désactivée » en 2 s au plus, avec un email « Entrée confirmée ». Un badge inconnu donne « ACCES REFUSE » et un bip grave.
3. **Délai de sortie :** repassez le badge, alarme désactivée. L'app passe à « Activée », et l'OLED affiche « DELAI DE SORTIE — Sortez : 20 s » avec un bip court chaque seconde. Pendant ces 20 s, bougez devant le PIR : rien ne se déclenche. Ensuite, l'OLED affiche « SYSTEME ARME ».
4. **Intrusion :** après le délai de sortie, bougez devant le PIR. La sirène sonne, l'OLED affiche « ALERTE INTRUSION ! — Mouvement detecte » avec le compte à rebours, et l'app ouvre l'écran d'alerte. Un email part.
5. **Désactivation depuis l'app :** après les 5 s, sur l'écran Alerte, cliquez sur **Arrêter l'alarme** et saisissez le PIN. La sirène de la carte s'arrête en 2 s au plus. Le badge marche aussi, mais pas avant 5 s (« PATIENTEZ » sur l'OLED).
6. **Entrée sans badge :** alarme activée, dans l'app **Entrée sans badge** + PIN. L'OLED passe à « SYSTEME DESARME ».
7. **Présence :** alarme activée et délai de sortie terminé, restez à moins de 50 cm du laser plus longtemps que la durée réglée dans Paramètres (vous pouvez la baisser à 10 s pour tester). Le bandeau orange apparaît dans l'app, avec une notification du navigateur si elles sont activées.

**Le délai de sortie ne vaut que pour l'activation par badge.** Si l'alarme est activée depuis l'app alors que quelqu'un est dans la pièce, le PIR peut la déclencher tout de suite.

---

## 7. Problèmes courants

| Problème | Cause probable | Solution |
|---|---|---|
| L'OLED affiche **« Serveur injoignable »** | Le pare-feu Windows bloque Python | Au premier lancement avec `APP_HOST=0.0.0.0`, Windows demande l'autorisation : acceptez pour les **réseaux privés**. Sinon : **Pare-feu Windows Defender → Autoriser une application** et cochez Python (privé). Vérifiez aussi que votre WiFi est en profil **Privé** (Paramètres → Réseau → WiFi → Propriétés), pas Public. |
| Toujours **« Serveur injoignable »** | `APP_HOST` absent, ou mauvaise IP | Mettez `APP_HOST=0.0.0.0` dans `.env` et redémarrez le serveur. Vérifiez l'IP avec `ipconfig`. Test simple : sur un téléphone connecté au même WiFi, ouvrez `http://IP-DU-PC:5000`. |
| L'OLED reste sur **« WiFi... »** | WiFi 5 GHz, ou nom / mot de passe erronés | L'ESP32 ne capte que le **2,4 GHz**. Si la box fusionne les deux bandes sous un seul nom, créez un réseau 2,4 GHz séparé (ou utilisez un partage de connexion de téléphone en 2,4 GHz). Les majuscules et les espaces du nom comptent. |
| Ça marchait, puis **« Serveur injoignable »** | L'IP du PC a changé (redémarrage, autre WiFi) | Relancez `ipconfig`, mettez à jour `SERVER_URL` dans `config.h` et téléversez. Pour que ça n'arrive plus : réservez l'IP du PC dans les réglages de la box (« bail DHCP statique »). |
| L'OLED affiche **« ERREUR CONFIG — Jeton refuse »** | `BOARD_TOKEN` différent entre `.env` et `config.h`, ou absent du `.env` | Mettez exactement la même valeur des deux côtés, redémarrez le serveur et téléversez. |
| Les emails n'arrivent pas | Dossier spam, ou `.env` incomplet | Regardez les **spams** et marquez l'email comme « non spam ». Lancez `python test_email.py votre@adresse` : il affiche la cause. Le terminal du serveur affiche aussi les erreurs d'envoi. |
| « Identifiants refusés » à l'envoi d'email | Mot de passe Gmail normal au lieu du mot de passe d'application | Créez un mot de passe d'application (section 2). |
| `.\.venv\Scripts\activate` : « l'exécution de scripts est désactivée » | Règle de sécurité de PowerShell | Une fois : `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, puis réessayez. |
| `python` n'est pas reconnu | Python absent du PATH | Réinstallez Python en cochant « Add python.exe to PATH », ou utilisez `py` à la place de `python`. |
| Le Moniteur série affiche « Erreur VL53L0X » ou « Erreur OLED » | Câblage I2C | Vérifiez SDA → 21, SCL → 22, l'alimentation 3V3 et GND. |
| Le badge n'est jamais lu | Câblage SPI du RC522 | Vérifiez les 7 fils et l'alimentation en **3,3 V**. |
| La présence devant la porte n'est jamais signalée | Alarme désactivée, délai de sortie en cours, ou durée trop longue | Le laser ne surveille que l'alarme activée, après les 20 s du délai de sortie. Restez à moins de 50 cm plus longtemps que la durée réglée dans Paramètres. |
| Les modifications du code ne s'appliquent pas | Rechargement automatique coupé avec `APP_HOST=0.0.0.0` | Redémarrez le serveur (`Ctrl + C`, puis `python app.py`). |
| Les notifications du navigateur ne sont pas proposées | Elles exigent une adresse sûre | Elles marchent sur `http://127.0.0.1:5000` (sur le PC), pas sur `http://192.168.x.x:5000`. |

---

## Où trouver quoi

| Fichier ou dossier | Rôle |
|---|---|
| `app.py` | Routes de l'app et de l'API de la carte (`/api/etat`, `/api/badge`, `/api/intrusion`, `/api/presence`) |
| `database.py` | Tables SQLite, créées et mises à jour au démarrage |
| `emails.py` | Envoi des emails (SMTP Gmail) |
| `badges.py` | Badge RFID : format de l'UID, association |
| `validation.py` | Règles de saisie côté serveur |
| `templates/`, `static/` | Écrans de l'app (HTML, CSS, JavaScript) |
| `code_arduino/` | Code de la carte ESP32 (`config.h` à créer) |
| `simulate_board.py` | Simule la carte |
| `seed_events.py` | Ajoute ou retire des événements d'exemple |
| `test_email.py` | Vérifie l'envoi d'emails |

**Ne jamais publier sur GitHub :** `.env`, `code_arduino/config.h` et `instance/`. Ils sont déjà exclus par `.gitignore`.

---

## Prompt pour l'assistant IA (Copilot)

Pour vous faire guider pas à pas, ouvrez le projet dans VS Code, ouvrez **Copilot Chat** en **mode Agent**, puis copiez-collez le texte ci-dessous. Copilot vous demandera votre accord avant de lancer des commandes : lisez-les avant d'accepter.

Les secrets (mot de passe WiFi, Gmail, mot de passe d'application, jeton) restent de votre côté : vous les saisissez vous-même dans les fichiers, pas dans le chat.

~~~text
Tu es mon assistant pour installer et tester le projet SafeRoom, ouvert dans ce dossier. Réponds en français, simplement, étape par étape. Arrête-toi à la fin de chaque grande étape, résume ce qui est fait et attends ma confirmation avant de continuer. Je suis sous Windows : utilise PowerShell.

=== RÈGLES DE SÉCURITÉ (prioritaires sur tout le reste) ===
- Ne jamais afficher, recopier, résumer ni envoyer dans le chat le contenu de .env ou de code_arduino/config.h une fois que je les ai remplis : ni mot de passe WiFi, ni adresse et mot de passe Gmail, ni mot de passe d'application, ni BOARD_TOKEN.
- Pour vérifier ces fichiers, n'affiche que le NOM des réglages et s'ils sont remplis ou vides, jamais leur valeur.
- Ne me demande jamais de coller un secret dans le chat. C'est moi qui les tape directement dans les fichiers.
- Ne lance aucune commande qui affiche un secret (pas de « cat .env », pas d'affichage du jeton).
- Ne commite et ne pousse jamais .env, code_arduino/config.h ni le dossier instance/. Ils doivent rester exclus par .gitignore : vérifie-le avec « git status ».
- Avant toute action qui modifie mon système (installer un logiciel, changer le pare-feu, désinstaller), demande-moi mon accord.

=== ÉTAPE 1 : comprendre le projet ===
Lis README.md, app.py, simulate_board.py et code_arduino/code_arduino.ino, puis explique-moi le projet en 5 à 8 lignes : une carte ESP32 (badge RFID, PIR, laser VL53L0X, écran OLED, buzzer) reliée par WiFi à une application web Flask avec une base SQLite. Explique le rôle de chaque capteur (le laser ne surveille que lorsque l'alarme est activée, et signale une présence suspecte, jamais une intrusion), le délai de sortie de 20 secondes après l'activation par badge (PIR et laser ignorés), la règle des 5 secondes de sonnerie minimum, et les deux bandeaux de l'app (rouge pour une intrusion, orange pour une présence suspecte).

=== ÉTAPE 2 : installer l'application ===
1. Vérifie que Python 3.10 ou plus récent est installé (« python --version »). Sinon, explique-moi comment l'installer, sans le faire toi-même.
2. Crée l'environnement virtuel .venv, active-le et installe requirements.txt.
3. Si PowerShell bloque l'activation du venv, explique-moi la commande Set-ExecutionPolicy -Scope CurrentUser RemoteSigned et demande-moi avant de la lancer.

=== ÉTAPE 3 : créer .env et config.h ===
1. Trouve l'adresse IPv4 de mon PC avec « ipconfig » : prends celle de la section « Carte réseau sans fil Wi-Fi », jamais une carte virtuelle (« Connexion au réseau local* », VirtualBox, VPN, WSL) ni une carte Ethernet. Dis-moi quelle carte et quelle adresse tu as choisies.
2. Crée .env en copiant .env.example. Remplis toi-même :
   - SMTP_HOST=smtp.gmail.com et SMTP_PORT=587
   - APP_HOST=0.0.0.0 (ligne active, sans « # »)
   - APP_URL=http://<IP trouvée>:5000 (ligne active)
   Laisse VIDES SMTP_USER, SMTP_PASSWORD, SMTP_FROM et BOARD_TOKEN, avec juste au-dessus de chacune une ligne de commentaire bien visible : « # >>> À REMPLIR PAR MOI <<< ». Ne mets pas de valeur inventée à la place : un réglage vide laisse l'app écrire les emails dans le terminal, alors qu'une fausse valeur provoquerait des erreurs d'envoi.
3. Crée code_arduino/config.h en copiant code_arduino/config.example.h. Remplis SERVER_URL avec "http://<IP trouvée>:5000". Mets WIFI_SSID "METTRE_NOM_WIFI", WIFI_PASSWORD "METTRE_MOT_DE_PASSE_WIFI" et BOARD_TOKEN "METTRE_LE_MEME_JETON_QUE_DANS_ENV", avec un commentaire « // >>> À REMPLIR PAR MOI <<< » au-dessus.
4. Vérifie avec « git status » (ou « git check-ignore -v ») que .env et code_arduino/config.h sont bien ignorés.
5. Dis-moi précisément quelles lignes je dois remplir moi-même, dans quel fichier, et comment :
   - le jeton : je le crée moi-même dans un terminal avec   python -c "import secrets; print(secrets.token_hex(16))"   puis je colle la MÊME valeur dans .env (BOARD_TOKEN) et dans config.h (BOARD_TOKEN). Ne lance pas cette commande toi-même ;
   - le mot de passe d'application Gmail : rappelle-moi les étapes de la section 2 du README (validation en deux étapes, puis https://myaccount.google.com/apppasswords) ;
   - le WiFi : réseau 2,4 GHz obligatoire.
   Attends que je te confirme que c'est fait. Ensuite, vérifie seulement que chaque réglage est rempli ou vide, sans afficher les valeurs, et que BOARD_TOKEN est rempli dans les deux fichiers.

=== ÉTAPE 4 : lancer le serveur et tester avec simulate_board.py ===
1. Lance « python app.py » dans un terminal séparé, qui reste ouvert. Si Windows demande d'autoriser Python dans le pare-feu, dis-moi d'accepter pour les réseaux privés.
2. Demande-moi d'ouvrir http://127.0.0.1:5000 et de créer un compte (avec un code PIN à 4 chiffres). Attends ma confirmation.
3. Si j'ai rempli Gmail, propose « python test_email.py <mon adresse> » et demande-moi l'adresse à utiliser.
4. Guide-moi dans le scénario de la section 6.A du README, en lançant les commandes dans un autre terminal et en me disant à chaque fois ce que je dois voir dans l'app :
   - python simulate_board.py --once  (la carte doit apparaître « connectée »)
   - association du badge : je clique sur « Paramètres > Associer un badge » dans l'app, puis tu lances python simulate_board.py --scan 3AF2910C dans les 30 secondes
   - --scan 3AF2910C de nouveau : alarme désactivée, puis activée
   - --mouvement : intrusion, écran Alerte, règle des 5 secondes (le simulateur n'a pas de délai de sortie : l'intrusion est immédiate)
   - --presence, alarme activée : bandeau orange sur tous les écrans, notification du navigateur si elles sont activées dans Paramètres, et présence en orange dans l'historique. Alarme désactivée, la présence est ignorée
5. Si une commande échoue, explique la cause probable en t'appuyant sur la section 7 du README.

=== ÉTAPE 5 : vérifier le câblage de l'ESP32 ===
Lis les broches définies dans code_arduino/code_arduino.ino (section 1) et compare-les avec le tableau de la section 4 du README. Donne-moi une liste à cocher, composant par composant (OLED, VL53L0X, RC522, PIR, buzzer), avec chaque fil (broche du composant -> broche de l'ESP32) et la bonne alimentation. Insiste sur les risques : RC522 en 3,3 V seulement, toutes les masses (GND) reliées, OLED et VL53L0X sur les mêmes SDA/SCL. Fais-moi confirmer chaque composant un par un. Si une broche du code diffère du README, signale-le-moi au lieu de modifier le code.

=== ÉTAPE 6 : téléverser sur l'ESP32 ===
1. Explique-moi comment installer dans l'IDE Arduino 2 la carte « esp32 » d'Espressif et les bibliothèques de la section 5 du README (Adafruit SSD1306, Adafruit GFX, Adafruit_VL53L0X, MFRC522, ArduinoJson version 7).
2. Si arduino-cli est disponible, propose de compiler d'abord pour vérifier (carte esp32:esp32:esp32) et demande mon accord avant de téléverser.
3. Guide-moi pour choisir « ESP32 Dev Module » et le bon port COM, pour téléverser (bouton BOOT si « Failed to connect »), puis pour ouvrir le Moniteur série à 115200 bauds.
4. Explique-moi ce que je dois voir : « WiFi connecte, IP de la carte : ... », puis « Systeme pret ! », et sur l'écran OLED « SYSTEME ARME » ou « SYSTEME DESARME ». Ensuite, guide-moi dans les tests de la section 6.B du README avec la vraie carte : badge, délai de sortie de 20 s (compte à rebours et bips courts sur la carte, PIR et laser ignorés), intrusion, arrêt depuis l'app, et présence devant la porte (bandeau orange).
5. Si l'écran affiche « Serveur injoignable », « WiFi... » ou « ERREUR CONFIG », aide-moi avec la section 7 du README, sans jamais afficher le contenu de .env ni de config.h.
~~~
