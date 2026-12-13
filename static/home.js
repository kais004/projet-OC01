'use strict';

const $ = (id) => document.getElementById(id);

const POLL_INTERVAL = 5000; // ms entre deux appels à /status

const alarmCard = $('alarm');
const alarmButton = $('alarm-button');
const board = $('board');
const dialog = $('pin-dialog');
const pinInput = $('pin');
const pinError = $('pin-error');
const pinSubmit = $('pin-submit');

let alarmActive = alarmCard.dataset.active === 'true';
let alarmRinging = false; // mis à jour par render()

// Dates et liste d'événements : fonctions communes dans events.js (chargé avant ce fichier)
const { formatDate } = EventsUI;

/* ---------- Affichage de l'état ---------- */

// Ne réécrit le texte que s'il change : les lecteurs d'écran ne le répètent pas
function setText(element, text) {
  if (element.textContent !== text) element.textContent = text;
}

/* ---------- Alarme déclenchée ----------
   Bandeau et notification : alert-banner.js. Quand l'alarme se met à sonner,
   l'accueil ouvre l'écran Alerte, une seule fois par alerte. */
function handleAlert(status) {
  AlertBanner.update(status);
  // Alarme déclenchée depuis moins de 5 s : bouton de la fenêtre PIN en attente
  AlertBanner.holdButton(pinSubmit, 'Désactiver', AlertBanner.stopWait(status));
  if (status.alarm_ringing && !AlertBanner.wasSeen(status)) {
    AlertBanner.markSeen(status);
    location.href = '/alerte';
  }
}

/* ---------- Porte simulée ---------- */
let doorTimer;

function renderDoor(door) {
  $('door-pill').dataset.open = String(door.open);
  setText($('door-text'), door.open ? 'Porte : ouverte' : 'Porte : fermée');
  // Refermée à l'heure exacte, sans attendre le prochain appel à /status
  clearTimeout(doorTimer);
  if (door.open) {
    doorTimer = setTimeout(() => renderDoor({ open: false }), door.seconds_left * 1000);
  }
}

function renderEvents(events) {
  const items = events.map((event) => EventsUI.createItem(event));
  $('event-list').replaceChildren(...items);
  $('event-empty').hidden = events.length > 0;
}

function render(status) {
  alarmActive = status.alarm_active;
  alarmCard.dataset.active = String(alarmActive);
  setText($('alarm-state-text'), alarmActive ? 'Activée' : 'Désactivée');
  setText($('alarm-description'),
    alarmActive ? 'La pièce est surveillée.' : "La pièce n'est pas surveillée.");
  // Alarme désactivée mais qui sonne : le bouton sert à l'arrêter (avec le PIN)
  alarmRinging = status.alarm_ringing;
  let buttonText = "Activer l'alarme";
  if (alarmActive) buttonText = "Désactiver l'alarme";
  else if (alarmRinging) buttonText = 'Arrêter la sonnerie';
  setText(alarmButton, buttonText);

  const { connected, last_contact: lastContact } = status.board;
  board.dataset.connected = String(connected);
  let boardLabel = connected ? 'Carte connectée' : 'Carte déconnectée';
  // Si la carte s'est déjà manifestée, on indique quand : plus facile à vérifier
  if (!connected && lastContact) boardLabel += ` · dernier contact ${formatDate(lastContact)}`;
  setText($('board-text'), boardLabel);
  board.title = lastContact
    ? `Dernier contact : ${formatDate(lastContact)}`
    : 'Aucun contact avec la carte pour le moment';

  handleAlert(status);
  renderDoor(status.door);
  renderEvents(status.events);
}

/* ---------- Mise à jour automatique (toutes les 5 secondes) ---------- */

// Augmente à chaque action : une réponse de /status partie avant l'action
// contient un état périmé, elle est alors ignorée.
let version = 0;
let pollTimer;

async function refresh() {
  clearTimeout(pollTimer);
  const startVersion = version;

  try {
    const response = await fetch('/status', { cache: 'no-store' });
    if (response.status === 401) {
      location.href = '/login';
      return;
    }
    if (!response.ok) throw new Error(response.statusText);
    const status = await response.json();
    if (startVersion === version) render(status);
  } catch {
    board.dataset.connected = 'false';
    setText($('board-text'), 'Serveur injoignable');
  }

  // En arrière-plan (autre onglet, écran éteint), on arrête d'interroger le serveur
  if (!document.hidden) pollTimer = setTimeout(refresh, POLL_INTERVAL);
}

document.addEventListener('visibilitychange', () => {
  if (document.hidden) clearTimeout(pollTimer);
  else refresh();
});

/* ---------- Activer / désactiver ---------- */

async function post(url, data = {}) {
  const response = await fetch(url, { method: 'POST', body: new URLSearchParams(data) });
  if (response.status === 401) {
    location.href = '/login';
    return new Promise(() => {}); // la page change : on n'affiche rien
  }
  const result = await response.json();
  if (result.status) {
    version += 1;
    render(result.status);
  }
  return result;
}

let toastTimer;
function showToast(message, isError = false) {
  const toast = $('toast');
  toast.textContent = message;
  toast.classList.toggle('is-error', isError);
  toast.classList.add('is-visible');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove('is-visible'), 4000);
}

const SERVER_ERROR = 'Serveur injoignable. Réessayez.';

alarmButton.addEventListener('click', async () => {
  if (alarmActive || alarmRinging) {
    openPinDialog();
    return;
  }
  alarmButton.disabled = true;
  try {
    const result = await post('/alarm/on');
    showToast(result.message, !result.ok);
  } catch {
    showToast(SERVER_ERROR, true);
  } finally {
    alarmButton.disabled = false;
  }
});

/* ---------- Fenêtre du code PIN ---------- */

function setPinError(message) {
  setText(pinError, message);
  if (message) pinInput.setAttribute('aria-invalid', 'true');
  else pinInput.removeAttribute('aria-invalid');
}

function openPinDialog() {
  setText($('pin-title'), alarmButton.textContent); // « Désactiver l'alarme » ou « Arrêter la sonnerie »
  $('pin-form').reset();
  setPinError('');
  dialog.showModal();
  pinInput.focus();
}

pinInput.addEventListener('input', () => {
  const digits = pinInput.value.replace(/\D/g, '').slice(0, 4);
  if (pinInput.value !== digits) pinInput.value = digits;
});

$('pin-cancel').addEventListener('click', () => dialog.close());

$('pin-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const pin = pinInput.value.trim();
  if (!/^[0-9]{4}$/.test(pin)) {
    setPinError('Le code PIN doit avoir 4 chiffres.');
    pinInput.focus();
    return;
  }

  pinSubmit.disabled = true;
  pinSubmit.textContent = 'Vérification…';
  try {
    const result = await post('/alarm/off', { pin });
    if (result.ok) {
      dialog.close();
      showToast(result.message);
    } else {
      setPinError(result.message);
      pinInput.value = '';
      pinInput.focus();
    }
  } catch {
    setPinError(SERVER_ERROR);
  } finally {
    if (!AlertBanner.isHeld(pinSubmit)) { // sinon, le compte à rebours le réactivera
      pinSubmit.disabled = false;
      pinSubmit.textContent = 'Désactiver';
    }
  }
});

/* ---------- Démarrage ---------- */
render(JSON.parse($('initial-status').textContent));
pollTimer = setTimeout(refresh, POLL_INTERVAL);
