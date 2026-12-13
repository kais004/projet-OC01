// Modèle de configuration de la carte.
// Copiez ce fichier sous le nom config.h (dans ce même dossier), puis remplissez-le.
// config.h contient vos mots de passe : ne le partagez pas (il est exclu par .gitignore).

// Réseau WiFi (2,4 GHz : l'ESP32 ne capte pas le 5 GHz)
#define WIFI_SSID      "NomDuWiFi"
#define WIFI_PASSWORD  "MotDePasseWiFi"

// Adresse du serveur Flask sur le réseau local.
// Sur le PC : commande « ipconfig », ligne « Adresse IPv4 » (par ex. 192.168.1.20).
// Le serveur doit être lancé avec APP_HOST=0.0.0.0 dans son .env.
#define SERVER_URL     "http://192.168.1.20:5000"

// Même valeur que BOARD_TOKEN dans le fichier .env du serveur
#define BOARD_TOKEN    "remplacez-moi"
