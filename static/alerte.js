'use strict';

// Écran Alerte intrusion. L'état vient de /status ; l'arrêt passe par POST /alarm/off,
// avec la même vérification du PIN que sur les autres écrans.
const $ = (id) => document.getElementById(id);

const POLL_INTERVAL = 5000;   // ms entre deux appels à /status
const REDIRECT_DELAY = 3000;  // ms avant le retour à l'accueil après l'arrêt

const dialog = $('pin-dialog');
const pinInput = $('pin');
const pinError = $('pin-error');
const pinSubmit = $('pin-submit');

let status = JSON.parse($('initial-status').textContent);
let stopped = false; // vrai après l'arrêt : l'écran ne bouge plus

function setText(element, text) {
  if (element.textContent !== text) element.textContent = text;
}

/* ---------- Heures ---------- */

// « Alerte à 14:05 », « Alerte hier à 14:05 », « Alerte le 12 déc. à 14:05 »
function momentText(iso, prefix) {
  const day = EventsUI.dayLabel(iso);
  const time = EventsUI.formatTime(iso);
  if (day === "Aujourd'hui") return `${prefix} à ${time}`;
  if (day === 'Hier') return `${prefix} hier à ${time}`;
  return `${prefix} le ${day} à ${time}`;
}

// « depuis 35 s », « depuis 2 min », « depuis 1 h 05 »
function sinceText(iso) {
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(iso)) / 1000));
  if (seconds < 60) return `depuis ${seconds} s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `depuis ${minutes} min`;
  return `depuis ${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')}`;
}

function renderClock() {
  if (stopped || !status.alarm_ringing || !status.ringing_since) {
    setText($('alert-since'), '');
    return;
  }
  setText($('alert-since'), `· ${sinceText(status.ringing_since)}`);
}

/* ---------- Affichage ---------- */

function render() {
  if (stopped) return;
  const ringing = status.alarm_ringing;
  document.body.classList.toggle('alert-page', ringing); // fond rouge seulement pendant l'alerte
  $('alert-active').hidden = !ringing;
  $('alert-none').hidden = ringing;
  $('alert-home').hidden = !ringing; // sans alerte, le bouton de la carte suffit

  if (ringing) {
    AlertBanner.markSeen(status); // l'accueil ne redirigera plus vers cette alerte
    setText($('alert-reason'), status.ringing_reason || 'Cause inconnue');
    setText($('alert-time'), status.ringing_since ? momentText(status.ringing_since, 'Alerte') : '');
  } else {
    setText($('alert-last'), status.last_intrusion_at
      ? `${momentText(status.last_intrusion_at, 'Dernière intrusion')}.`
      : 'Aucune intrusion enregistrée.');
    if (dialog.open) dialog.close(); // arrêtée ailleurs (autre écran, autre téléphone)
  }
  renderClock();
  AlertBanner.update(status); // notification du navigateur (pas de bandeau sur cet écran)
  // Alarme déclenchée depuis moins de 5 s : boutons d'arrêt en attente (alert-banner.js)
  const wait = AlertBanner.stopWait(status);
  AlertBanner.holdButton($('stop-button'), "Arrêter l'alarme", wait);
  AlertBanner.holdButton(pinSubmit, 'Arrêter', wait);
}

/* ---------- Mise à jour (toutes les 5 s) et horloge (chaque seconde) ---------- */

let pollTimer;
async function refresh() {
  clearTimeout(pollTimer);
  if (stopped) return;
  try {
    const response = await fetch('/status', { cache: 'no-store' });
    if (response.status === 401) {
      location.href = '/login?next=/alerte';
      return;
    }
    if (response.ok) {
      status = await response.json();
      render();
    }
  } catch {
    // Serveur injoignable : on réessaie au prochain tour
  }
  if (!document.hidden && !stopped) pollTimer = setTimeout(refresh, POLL_INTERVAL);
}

document.addEventListener('visibilitychange', () => {
  if (document.hidden) clearTimeout(pollTimer);
  else refresh();
});

setInterval(renderClock, 1000);

/* ---------- Arrêt avec le code PIN ---------- */

function setPinError(message) {
  setText(pinError, message);
  if (message) pinInput.setAttribute('aria-invalid', 'true');
  else pinInput.removeAttribute('aria-invalid');
}

function showStopped() {
  stopped = true;
  clearTimeout(pollTimer);
  $('alert-active').hidden = true;
  $('alert-none').hidden = true;
  $('alert-home').hidden = true;
  $('alert-stopped').hidden = false;
  setTimeout(() => { location.href = '/home'; }, REDIRECT_DELAY);
}

$('stop-button').addEventListener('click', () => {
  $('pin-form').reset();
  setPinError('');
  dialog.showModal();
  pinInput.focus();
});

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
  try {
    const response = await fetch('/alarm/off', { method: 'POST', body: new URLSearchParams({ pin }) });
    if (response.status === 401) {
      location.href = '/login?next=/alerte';
      return;
    }
    const result = await response.json();
    if (result.status) status = result.status;
    if (result.ok && !status.alarm_ringing) {
      dialog.close();
      showStopped();
      return;
    }
    setPinError(result.message);
    pinInput.value = '';
    pinInput.focus();
    render(); // le 5e échec relance l'alerte : heure et cause à jour
  } catch {
    setPinError('Serveur injoignable. Réessayez.');
  } finally {
    if (!AlertBanner.isHeld(pinSubmit)) pinSubmit.disabled = false;
  }
});

/* ---------- Démarrage ---------- */
render();
pollTimer = setTimeout(refresh, POLL_INTERVAL);
