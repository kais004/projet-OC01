// SafeRoom : carte ESP32 du système d'alarme.
//
// Le serveur Flask décide de tout ; la carte lit les capteurs, affiche et sonne :
// - badge RFID : envoyé à /api/badge, qui active ou désactive l'alarme (et l'app suit) ;
// - PIR (dans la pièce) : un mouvement alarme activée = intrusion (/api/intrusion) ;
// - laser VL53L0X (devant la porte), alarme activée seulement : quelqu'un reste à moins de
//   SEUIL_DISTANCE_MM plus de presence_limit_seconds (réglé dans l'app) = présence
//   suspecte (/api/presence) ;
// - délai de sortie : 20 s après l'activation par badge, le PIR et le laser sont ignorés
//   (compte à rebours sur l'écran, bips courts) pour laisser le temps de sortir ;
// - /api/etat, lu toutes les 2 s : état de l'alarme, sonnerie, réglages.
// Une alarme déclenchée sonne au moins 5 s : le serveur refuse l'arrêt avant, même au badge.
//
// Bibliothèques (Gestionnaire de bibliothèques de l'IDE Arduino) :
// Adafruit SSD1306, Adafruit GFX, Adafruit_VL53L0X, MFRC522, ArduinoJson (version 7).

#include <Wire.h>
#include <SPI.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include "Adafruit_VL53L0X.h"
#include <MFRC522.h>

#if __has_include("config.h")
#include "config.h"
#else
#error "Copiez config.example.h en config.h et remplissez-le (WiFi, adresse du serveur, BOARD_TOKEN)."
#endif


// ==========================================
// 1. CONFIGURATION DES BROCHES
// ==========================================
// Bus I2C (OLED + VL53L0X partagent les mêmes broches)
#define I2C_SDA_PIN   21
#define I2C_SCL_PIN   22

// Lecteur RFID (Bus SPI : MOSI=23, MISO=19, SCK=18 par défaut sur ESP32)
#define RFID_SS_PIN   5
#define RFID_RST_PIN  4

// Capteur PIR & Buzzer
#define PIR_PIN       13
#define BUZZER_PIN    27


// ==========================================
// 2. PARAMÈTRES
// ==========================================
const int SEUIL_DISTANCE_MM = 500;                // présence : quelqu'un à moins de 50 cm de la porte
const unsigned long INTERVALLE_ETAT_MS = 2000;    // lecture de /api/etat
const unsigned long INTERVALLE_CAPTEURS_MS = 200; // lecture du PIR et du laser
const unsigned long TOLERANCE_ABSENCE_MS = 1000;  // trou de mesure < 1 s : même présence
const unsigned long NOUVEL_ESSAI_MS = 5000;       // nouvel envoi si le serveur n'a pas répondu
const unsigned long DUREE_MESSAGE_MS = 2500;      // message après un badge
const unsigned long DELAI_WIFI_MS = 10000;        // entre deux tentatives de reconnexion
const unsigned long DELAI_SORTIE_MS = 20000;      // délai de sortie après l'activation par badge
const uint16_t TIMEOUT_HTTP_MS = 3000;


// ==========================================
// 3. OBJETS ET ÉTAT
// ==========================================
#define SCREEN_WIDTH 128
#define SCREEN_HEIGHT 64
Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, -1);
Adafruit_VL53L0X lox = Adafruit_VL53L0X();
MFRC522 rfid(RFID_SS_PIN, RFID_RST_PIN);

// État reçu du serveur (la référence : l'app et la carte affichent la même chose)
bool etatRecu = false;
bool systemeArme = false;            // alarm_active
bool alarmeSonne = false;            // alarm_ringing
unsigned long arretPossibleA = 0;    // millis() à partir duquel l'arrêt est possible (règle des 5 s)
String causeAlerte = "";
unsigned long limitePresenceMs = 30000;
bool modeEnregistrement = false;

// Connexion
bool serveurJoignable = false;
bool jetonRefuse = false;            // BOARD_TOKEN absent ou différent côté serveur
unsigned long dernierEssaiWiFi = 0;

// Intrusion non transmise (serveur injoignable) : la carte sonne seule et réessaie
bool intrusionEnAttente = false;
String causeEnAttente = "";
unsigned long dernierEssaiIntrusion = 0;

// Présence devant la porte
unsigned long debutPresence = 0;     // 0 = personne
unsigned long derniereVuePresence = 0;
bool presenceSignalee = false;
unsigned long dernierEssaiPresence = 0;

// Délai de sortie : millis() de fin (0 = pas de délai en cours)
unsigned long finDelaiSortie = 0;

// Rythme de la boucle
unsigned long dernierEtat = 0;
unsigned long dernierCheckCapteurs = 0;
unsigned long messageJusqua = 0;     // message temporaire affiché jusqu'à
int frequenceSirene = 0;             // 0 = silence


// ==========================================
// 4. ÉCRAN OLED ET BIPS
// ==========================================
// La police de l'écran n'a pas d'accents : « Détecté » devient « Detecte ».
String sansAccents(String texte) {
  const char* avec[] = {"é", "è", "ê", "ë", "à", "â", "î", "ï", "ô", "ù", "û", "ü", "ç",
                        "É", "È", "Ê", "À", "Ç", "œ", "’", "«", "»"};
  const char* sans[] = {"e", "e", "e", "e", "a", "a", "i", "i", "o", "u", "u", "u", "c",
                        "E", "E", "E", "A", "C", "oe", "'", "\"", "\""};
  for (size_t i = 0; i < sizeof(avec) / sizeof(avec[0]); i++) {
    texte.replace(avec[i], sans[i]);
  }
  return texte;
}

String ecranActuel = "";

// N'efface et ne redessine l'écran que si le texte change (pas de scintillement)
void afficherOLED(String ligne1, String ligne2 = "", String ligne3 = "") {
  ligne1 = sansAccents(ligne1).substring(0, 21);  // 21 caractères par ligne
  ligne2 = sansAccents(ligne2).substring(0, 21);
  ligne3 = sansAccents(ligne3).substring(0, 21);
  String cle = ligne1 + "|" + ligne2 + "|" + ligne3;
  if (cle == ecranActuel) return;
  ecranActuel = cle;

  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(WHITE);
  display.setCursor(0, 5);
  display.println(ligne1);
  if (ligne2 != "") {
    display.setCursor(0, 25);
    display.println(ligne2);
  }
  if (ligne3 != "") {
    display.setCursor(0, 45);
    display.println(ligne3);
  }
  display.display();
}

// Message affiché quelques secondes (résultat d'un badge), puis retour à l'écran normal
void afficherMessage(String ligne1, String ligne2 = "", String ligne3 = "") {
  afficherOLED(ligne1, ligne2, ligne3);
  messageJusqua = millis() + DUREE_MESSAGE_MS;
}

void bipValide() {
  tone(BUZZER_PIN, 2000);
  delay(150);
  noTone(BUZZER_PIN);
  frequenceSirene = 0;
}

void bipErreur() {
  tone(BUZZER_PIN, 400);
  delay(400);
  noTone(BUZZER_PIN);
  frequenceSirene = 0;
}


// Délai de sortie en cours ? (calcul sûr même quand millis() repasse à 0)
bool delaiSortieEnCours() {
  return finDelaiSortie != 0 && (long)(millis() - finDelaiSortie) < 0;
}

// Secondes restantes du délai de sortie, arrondies au-dessus (20, 19… 1)
unsigned long secondesSortie() {
  return (finDelaiSortie - millis() + 999) / 1000;
}


// ==========================================
// 5. ÉCHANGES AVEC LE SERVEUR
// ==========================================
// Envoie une requête à l'API. Renvoie le code HTTP (0 ou moins : serveur injoignable).
int appelServeur(const char* methode, const String& chemin, const String& corps, JsonDocument& reponse) {
  if (WiFi.status() != WL_CONNECTED) {
    serveurJoignable = false;
    return -1;
  }
  HTTPClient http;
  http.setConnectTimeout(TIMEOUT_HTTP_MS);
  http.setTimeout(TIMEOUT_HTTP_MS);
  if (!http.begin(String(SERVER_URL) + chemin)) {
    serveurJoignable = false;
    return -1;
  }
  http.addHeader("X-Board-Token", BOARD_TOKEN);

  int code;
  if (strcmp(methode, "GET") == 0) {
    code = http.GET();
  } else {
    http.addHeader("Content-Type", "application/json");
    code = http.POST(corps);
  }
  if (code > 0) {
    deserializeJson(reponse, http.getString());
  }
  http.end();

  serveurJoignable = code > 0;
  jetonRefuse = (code == 401 || code == 503);
  if (jetonRefuse) {
    Serial.println("Jeton refuse : verifiez BOARD_TOKEN dans config.h et dans le .env du serveur");
  }
  return code;
}

// Met à jour l'état de la carte avec la réponse du serveur
void appliquerEtat(JsonDocument& etat) {
  if (!etat["alarm_active"].is<bool>()) return;
  etatRecu = true;
  systemeArme = etat["alarm_active"];
  alarmeSonne = etat["alarm_ringing"];
  float attente = etat["stop_available_in"] | 0.0;
  arretPossibleA = millis() + (unsigned long)(attente * 1000);
  causeAlerte = String(etat["ringing_reason"] | "");
  limitePresenceMs = (unsigned long)(etat["presence_limit_seconds"] | 30) * 1000UL;
  modeEnregistrement = etat["enroll_mode"] | false;
  // Alarme désactivée (badge, app) ou déclenchée : plus de délai de sortie
  if (!systemeArme || alarmeSonne) finDelaiSortie = 0;
}

void lireEtatServeur() {
  JsonDocument reponse;
  if (appelServeur("GET", "/api/etat", "", reponse) == 200) {
    appliquerEtat(reponse);
  }
}

// UID du badge en hexadécimal, par ex. « 71771E07 »
String uidBadge() {
  String uid = "";
  for (byte i = 0; i < rfid.uid.size; i++) {
    if (rfid.uid.uidByte[i] < 0x10) uid += "0";
    uid += String(rfid.uid.uidByte[i], HEX);
  }
  uid.toUpperCase();
  return uid;
}

// Le serveur vérifie le badge et décide (activer, désactiver, refuser, attendre).
void traiterBadge(const String& uid) {
  afficherOLED("Badge lu", "Verification...");

  JsonDocument corpsJson;
  corpsJson["uid"] = uid;
  String corps;
  serializeJson(corpsJson, corps);

  JsonDocument reponse;
  int code = appelServeur("POST", "/api/badge", corps, reponse);
  if (code <= 0) {
    bipErreur();
    afficherMessage("Serveur injoignable", "Badge non verifie", "Reessayez");
    return;
  }
  if (jetonRefuse) {
    bipErreur();
    afficherMessage("ERREUR CONFIG", "Jeton de la carte", "refuse");
    return;
  }

  appliquerEtat(reponse);
  String resultat = String(reponse["result"] | "");
  Serial.println("Badge " + uid + " : " + resultat);

  if (resultat == "armed") {
    // Délai de sortie : 20 s pour quitter la pièce avant que le PIR et le laser surveillent
    bipValide();
    finDelaiSortie = millis() + DELAI_SORTIE_MS;
    messageJusqua = 0;  // l'écran affiche tout de suite le compte à rebours
  } else if (resultat == "disarmed") {
    bipValide();
    afficherMessage("ACCES AUTORISE", "Alarme desactivee", "Porte ouverte");
  } else if (resultat == "enrolled") {
    bipValide();
    delay(100);
    bipValide();
    afficherMessage("BADGE ASSOCIE", "Nouveau badge", "enregistre");
  } else if (resultat == "wait") {
    // Règle des 5 secondes : l'alarme sonne encore un peu
    bipErreur();
    int secondes = reponse["seconds"] | 1;
    afficherMessage("PATIENTEZ", "Arret possible dans", String(secondes) + " s");
  } else if (resultat == "refused") {
    bipErreur();
    afficherMessage("ACCES REFUSE", String(reponse["message"] | "Badge refuse"),
                    systemeArme ? "Systeme toujours ARME" : "Systeme DESARME");
  } else {
    bipErreur();
    afficherMessage("ERREUR", "Reponse inattendue");
  }
}

// Mouvement dans la pièce alarme activée. Si le serveur ne répond pas,
// la carte sonne quand même et réessaie toutes les 5 s.
void signalerIntrusion(const String& cause) {
  causeEnAttente = cause;
  dernierEssaiIntrusion = millis();

  JsonDocument corpsJson;
  corpsJson["cause"] = cause;
  String corps;
  serializeJson(corpsJson, corps);

  JsonDocument reponse;
  if (appelServeur("POST", "/api/intrusion", corps, reponse) == 200) {
    intrusionEnAttente = false;
    appliquerEtat(reponse);
    Serial.println("Intrusion signalee : " + cause);
  } else {
    if (!intrusionEnAttente) Serial.println("Intrusion NON transmise : alarme locale, nouvel essai...");
    intrusionEnAttente = true;
  }
}

// Présence prolongée devant la porte. Renvoie true si le serveur l'a reçue.
bool signalerPresence() {
  dernierEssaiPresence = millis();
  JsonDocument reponse;
  bool ok = appelServeur("POST", "/api/presence", "{}", reponse) == 200;
  if (ok) {
    appliquerEtat(reponse);
    Serial.println("Presence signalee devant la porte");
  }
  return ok;
}


// ==========================================
// 6. CAPTEURS, SIRÈNE, WIFI, ÉCRAN
// ==========================================
void surveillerCapteurs() {
  unsigned long maintenant = millis();

  // Surveillance seulement alarme activée, et pas pendant le délai de sortie
  if (!etatRecu || !systemeArme || delaiSortieEnCours()) {
    debutPresence = 0;  // la présence se mesure de zéro une fois la surveillance commencée
    presenceSignalee = false;
    return;
  }

  // PIR (dans la pièce) : intrusion, sauf si l'alarme sonne déjà
  if (!alarmeSonne && !intrusionEnAttente && digitalRead(PIR_PIN) == HIGH) {
    signalerIntrusion("Mouvement détecté");
  }

  // Laser (devant la porte) : présence prolongée, jamais une intrusion
  VL53L0X_RangingMeasurementData_t mesure;
  lox.rangingTest(&mesure, false);
  bool quelquun = (mesure.RangeStatus != 4 && mesure.RangeMilliMeter < SEUIL_DISTANCE_MM);

  if (quelquun) {
    if (debutPresence == 0) debutPresence = maintenant;
    derniereVuePresence = maintenant;
    bool delaiDepasse = maintenant - debutPresence >= limitePresenceMs;
    bool peutEssayer = dernierEssaiPresence == 0 || maintenant - dernierEssaiPresence >= NOUVEL_ESSAI_MS;
    if (delaiDepasse && !presenceSignalee && peutEssayer) {
      presenceSignalee = signalerPresence();  // une seule fois par présence
    }
  } else if (debutPresence != 0 && maintenant - derniereVuePresence > TOLERANCE_ABSENCE_MS) {
    debutPresence = 0;  // la personne est partie
    presenceSignalee = false;
  }
}

// Sirène : deux tons alternés, sans bloquer la lecture du badge.
// Délai de sortie : un bip court (100 ms) au début de chaque seconde.
void gererSirene() {
  int frequence = 0;
  if (alarmeSonne || intrusionEnAttente) {
    frequence = ((millis() / 300) % 2 == 0) ? 1500 : 800;
  } else if (delaiSortieEnCours()) {
    frequence = ((finDelaiSortie - millis()) % 1000 >= 900) ? 2500 : 0;
  }
  if (frequence == frequenceSirene) return;
  frequenceSirene = frequence;
  if (frequence == 0) noTone(BUZZER_PIN);
  else tone(BUZZER_PIN, frequence);
}

void verifierWiFi() {
  if (WiFi.status() == WL_CONNECTED) return;
  serveurJoignable = false;
  if (millis() - dernierEssaiWiFi >= DELAI_WIFI_MS) {
    dernierEssaiWiFi = millis();
    Serial.println("WiFi perdu, reconnexion...");
    WiFi.reconnect();
  }
}

void afficherEcranPrincipal() {
  if (millis() < messageJusqua) return;  // message de badge encore affiché

  if (WiFi.status() != WL_CONNECTED) {
    afficherOLED("WiFi...", "Connexion a", WIFI_SSID);
  } else if (intrusionEnAttente) {
    afficherOLED("ALERTE INTRUSION !", causeEnAttente, "Serveur injoignable");
  } else if (jetonRefuse) {
    afficherOLED("ERREUR CONFIG", "Jeton de la carte", "refuse");
  } else if (!serveurJoignable) {
    afficherOLED("Serveur injoignable", etatRecu ? (systemeArme ? "Dernier etat : ARME" : "Dernier etat : DESARME") : "",
                 "Nouvel essai...");
  } else if (!etatRecu) {
    afficherOLED("Connexion au", "serveur...");
  } else if (alarmeSonne) {
    String ligne3 = "Badge ou PIN (app)";
    if (millis() < arretPossibleA) {
      ligne3 = "Arret dans " + String((arretPossibleA - millis()) / 1000 + 1) + " s";
    }
    afficherOLED("ALERTE INTRUSION !", causeAlerte != "" ? causeAlerte : "Alarme declenchee", ligne3);
  } else if (modeEnregistrement) {
    afficherOLED("MODE ENREGISTREMENT", "Passez le nouveau", "badge");
  } else if (delaiSortieEnCours()) {
    afficherOLED("DELAI DE SORTIE", "Sortez : " + String(secondesSortie()) + " s", "Puis surveillance");
  } else if (systemeArme) {
    afficherOLED("SYSTEME ARME", "Surveillance active", "Badge pour desarmer");
  } else {
    afficherOLED("SYSTEME DESARME", "Acces autorise", "Badge pour armer");
  }
}


// ==========================================
// 7. SETUP
// ==========================================
void setup() {
  Serial.begin(115200);

  // Initialisation I2C
  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);

  // Initialisation OLED
  if (!display.begin(SSD1306_SWITCHCAPVCC, 0x3C)) {
    Serial.println("Erreur OLED");
    while (true);
  }
  afficherOLED("Initialisation...", "Demarrage capteurs");

  // Initialisation Capteur Laser VL53L0X
  if (!lox.begin()) {
    Serial.println("Erreur VL53L0X");
    afficherOLED("Erreur Capteur", "VL53L0X introuvable");
    while (true);
  }

  // Initialisation RFID
  SPI.begin();
  rfid.PCD_Init();

  // Initialisation PIR & Buzzer
  pinMode(PIR_PIN, INPUT);
  pinMode(BUZZER_PIN, OUTPUT);

  // WiFi : on attend au plus 15 s, la boucle continue ensuite à se reconnecter
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  afficherOLED("WiFi...", "Connexion a", WIFI_SSID);
  unsigned long debut = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - debut < 15000) {
    delay(250);
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("WiFi connecte, IP de la carte : ");
    Serial.println(WiFi.localIP());
    lireEtatServeur();
  } else {
    Serial.println("WiFi non connecte, nouvel essai dans la boucle");
  }

  Serial.println("Systeme pret !");
}


// ==========================================
// 8. LOOP PRINCIPAL
// ==========================================
void loop() {
  unsigned long maintenant = millis();
  verifierWiFi();

  // --- A. BADGE RFID : vérifié par le serveur ---
  if (rfid.PICC_IsNewCardPresent() && rfid.PICC_ReadCardSerial()) {
    String uid = uidBadge();
    Serial.println("Badge scanne - UID : " + uid);
    rfid.PICC_HaltA();
    rfid.PCD_StopCrypto1();
    traiterBadge(uid);
  }

  // --- B. ÉTAT DU SERVEUR (toutes les 2 s) : synchronisé avec l'app ---
  if (maintenant - dernierEtat >= INTERVALLE_ETAT_MS) {
    dernierEtat = maintenant;
    lireEtatServeur();
  }

  // --- C. INTRUSION NON TRANSMISE : nouvel essai toutes les 5 s ---
  if (intrusionEnAttente && maintenant - dernierEssaiIntrusion >= NOUVEL_ESSAI_MS) {
    signalerIntrusion(causeEnAttente);
  }

  // --- D. CAPTEURS (toutes les 200 ms) ---
  if (maintenant - dernierCheckCapteurs >= INTERVALLE_CAPTEURS_MS) {
    dernierCheckCapteurs = maintenant;
    surveillerCapteurs();
  }

  // --- E. FIN DU DÉLAI DE SORTIE ---
  if (finDelaiSortie != 0 && !delaiSortieEnCours()) {
    finDelaiSortie = 0;
    Serial.println("Fin du delai de sortie : surveillance active");
  }

  // --- F. SIRÈNE ET ÉCRAN ---
  gererSirene();
  afficherEcranPrincipal();
}
