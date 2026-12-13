'use strict';

const $ = (id) => document.getElementById(id);

const POLL_INTERVAL = 5000;  // ms entre deux lectures de l'état de l'alarme
const REDIRECT_DELAY = 3000; // ms avant le retour à l'accueil après la réussite

const form = $('entry-form');
const pinInput = $('entry-pin');
const pinError = $('entry-error');
const submitButton = $('entry-submit');

let finished = false; // vrai après la réussite : l'écran ne bouge plus
let pollTimer;

/* ---------- État de l'alarme ---------- */

function setText(element, text) {
  if (element.textContent !== text) element.textContent = text;
}

// Formulaire si l'alarme est activée ou sonne, message « vous pouvez entrer » sinon
function showAlarm(active, ringing = false) {
  const needsPin = active || ringing;
  $('alarm').dataset.active = String(active);
  setText($('alarm-state-text'), active ? 'Activée' : 'Désactivée');
  form.hidden = !needsPin;
  $('entry-done').hidden = needsPin;
}

// Alarme déclenchée depuis moins de 5 s : bouton en attente (alert-banner.js)
function applyWait(status) {
  AlertBanner.holdButton(submitButton, 'Confirmer mon entrée', AlertBanner.stopWait(status));
}

// L'alarme peut changer ailleurs (badge scanné, autre téléphone) : on relit l'état
async function refresh() {
  clearTimeout(pollTimer);
  if (finished) return;
  try {
    const response = await fetch('/status', { cache: 'no-store' });
    if (response.status === 401) {
      location.href = '/login';
      return;
    }
    if (response.ok) {
      const status = await response.json();
      if (!finished) showAlarm(status.alarm_active, status.alarm_ringing);
      AlertBanner.update(status); // bandeau d'alerte (alert-banner.js)
      if (!finished) applyWait(status);
    }
  } catch {
    // Serveur injoignable : on réessaie au prochain tour
  }
  if (!document.hidden && !finished) pollTimer = setTimeout(refresh, POLL_INTERVAL);
}

document.addEventListener('visibilitychange', () => {
  if (document.hidden) clearTimeout(pollTimer);
  else refresh();
});

/* ---------- Saisie du PIN ---------- */

function setPinError(message) {
  setText(pinError, message);
  if (message) pinInput.setAttribute('aria-invalid', 'true');
  else pinInput.removeAttribute('aria-invalid');
}

pinInput.addEventListener('input', () => {
  const digits = pinInput.value.replace(/\D/g, '').slice(0, 4);
  if (pinInput.value !== digits) pinInput.value = digits;
});

function succeed(message, redirectUrl, doorOpened) {
  finished = true;
  clearTimeout(pollTimer);
  showAlarm(false);
  $('door').hidden = !doorOpened; // l'animation démarre quand la porte apparaît
  setText($('entry-done-text'), message);
  $('entry-redirect').hidden = false;
  setTimeout(() => { location.href = redirectUrl; }, REDIRECT_DELAY);
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  const pin = pinInput.value.trim();
  if (!/^[0-9]{4}$/.test(pin)) {
    setPinError('Le code PIN doit avoir 4 chiffres.');
    pinInput.focus();
    return;
  }

  submitButton.disabled = true;
  submitButton.textContent = 'Vérification…';
  try {
    const response = await fetch(form.action, {
      method: 'POST',
      headers: { Accept: 'application/json' },
      body: new URLSearchParams({ pin }),
    });
    if (response.redirected || response.status === 401) {
      location.href = '/login'; // session expirée
      return;
    }
    const result = await response.json();
    if (result.status && !result.ok) applyWait(result.status); // le 5e échec relance l'alarme
    if (result.ok) {
      succeed(result.message, result.redirect, result.door_opened);
      return;
    }
    setPinError(result.message);
    pinInput.value = '';
    pinInput.focus();
  } catch {
    setPinError('Serveur injoignable. Réessayez.');
  } finally {
    if (!finished && !AlertBanner.isHeld(submitButton)) {
      submitButton.disabled = false;
      submitButton.textContent = 'Confirmer mon entrée';
    }
  }
});

/* ---------- Démarrage ---------- */
form.noValidate = true;
if ($('entry-redirect').hidden) {
  refresh(); // tout de suite : le délai de 5 s d'une alarme qui sonne doit s'afficher dès l'ouverture
} else {
  finished = true; // réussite affichée par le serveur (envoi sans JavaScript)
}
