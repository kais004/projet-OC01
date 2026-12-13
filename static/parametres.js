'use strict';

const $ = (id) => document.getElementById(id);

const ENROLL_POLL = 2000; // ms entre deux vérifications pendant le mode enregistrement
const LIMITS = JSON.parse($('limits').textContent); // durée de présence : min et max

const dialog = $('pin-dialog');
const pinInput = $('pin');
const pinError = $('pin-error');
const pinSubmit = $('pin-submit');

let status = JSON.parse($('initial-status').textContent);
let pendingAction = null; // action confirmée par le PIN : 'toggle' ou 'enroll'

const dateFormat = new Intl.DateTimeFormat('fr-FR', { dateStyle: 'long', timeStyle: 'short' });

function setText(element, text) {
  if (element.textContent !== text) element.textContent = text;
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

async function request(url, options = {}) {
  const response = await fetch(url, { cache: 'no-store', ...options });
  if (response.status === 401) {
    location.href = '/login'; // session expirée
    return new Promise(() => {});
  }
  return response.json();
}

/* ---------- Mon badge ---------- */

function renderBadge() {
  const { badge } = status;
  $('badge-none').hidden = Boolean(badge);
  $('badge-info').hidden = !badge;
  $('toggle-button').hidden = !badge;
  setText($('enroll-button'), badge ? 'Associer un nouveau badge' : 'Associer un badge');
  if (!badge) return;

  setText($('badge-uid'), badge.uid);
  $('badge-state').dataset.active = String(badge.active);
  setText($('badge-state-text'), badge.active ? 'Actif' : 'Désactivé');
  setText($('badge-date'), `Associé le ${dateFormat.format(new Date(badge.associated_at))}`);
  setText($('toggle-button'), badge.active ? 'Désactiver le badge' : 'Réactiver le badge');
}

/* ---------- Mode enregistrement ---------- */

let enrollTimer;
let pollTimer;
let enrollDeadline = 0;
let badgeIdBefore = null; // badge au début du mode : s'il change, le nouveau est associé

function setEnrolling(active) {
  $('enroll').hidden = !active;
  $('badge-buttons').hidden = active;
}

function setResult(text, kind = '') {
  setText($('enroll-result'), text);
  $('enroll-result').dataset.kind = kind;
}

function startEnrollment(secondsLeft) {
  badgeIdBefore = status.badge ? status.badge.id : null;
  enrollDeadline = Date.now() + secondsLeft * 1000;
  setResult('');
  setEnrolling(true);
  tick();
  clearInterval(enrollTimer);
  enrollTimer = setInterval(tick, 250);
  clearTimeout(pollTimer);
  pollTimer = setTimeout(poll, ENROLL_POLL);
}

// Compte à rebours et barre de progression (calculés sur l'heure de fin)
function tick() {
  const left = Math.max(0, enrollDeadline - Date.now());
  setText($('enroll-seconds'), String(Math.ceil(left / 1000)));
  $('enroll-bar').style.width = `${(left / 30000) * 100}%`;
}

function stopEnrollment(text, kind) {
  clearInterval(enrollTimer);
  clearTimeout(pollTimer);
  setEnrolling(false);
  setResult(text, kind);
  renderBadge();
}

async function poll() {
  try {
    status = await request('/parametres/badge/status');
    const changed = status.badge && status.badge.id !== badgeIdBefore;
    if (changed) {
      stopEnrollment('Badge associé ✓', 'success');
      return;
    }
    if (status.enroll.seconds_left <= 0) {
      stopEnrollment('Aucun badge détecté, réessayez.', 'error');
      return;
    }
  } catch {
    // Serveur injoignable : on réessaie au prochain tour
  }
  pollTimer = setTimeout(poll, ENROLL_POLL);
}

/* ---------- Confirmation par le code PIN ---------- */

const ACTIONS = {
  toggle() {
    const disabling = status.badge.active;
    return {
      title: disabling ? 'Désactiver le badge ?' : 'Réactiver le badge',
      text: disabling
        ? "En cas de perte : le badge n'ouvrira plus la porte, vous entrerez avec votre code PIN. Confirmez avec votre code PIN."
        : 'Le badge permettra de nouveau d’entrer. Confirmez avec votre code PIN.',
      button: disabling ? 'Désactiver' : 'Réactiver',
      url: '/parametres/badge/toggle',
      data: { active: disabling ? '0' : '1' },
    };
  },
  enroll() {
    return {
      title: status.badge ? 'Associer un nouveau badge' : 'Associer un badge',
      text: status.badge
        ? 'Le prochain badge passé devant le lecteur remplacera le badge actuel. Confirmez avec votre code PIN.'
        : 'Le prochain badge passé devant le lecteur sera associé. Confirmez avec votre code PIN.',
      button: 'Continuer',
      url: '/parametres/badge/enroll',
      data: {},
    };
  },
};

function setPinError(message) {
  setText(pinError, message);
  if (message) pinInput.setAttribute('aria-invalid', 'true');
  else pinInput.removeAttribute('aria-invalid');
}

function openPinDialog(action) {
  pendingAction = ACTIONS[action]();
  setText($('pin-title'), pendingAction.title);
  setText($('pin-text'), pendingAction.text);
  setText(pinSubmit, pendingAction.button);
  $('pin-form').reset();
  setPinError('');
  setResult('');
  dialog.showModal();
  pinInput.focus();
}

pinInput.addEventListener('input', () => {
  const digits = pinInput.value.replace(/\D/g, '').slice(0, 4);
  if (pinInput.value !== digits) pinInput.value = digits;
});

$('pin-cancel').addEventListener('click', () => dialog.close());
$('toggle-button').addEventListener('click', () => openPinDialog('toggle'));
$('enroll-button').addEventListener('click', () => openPinDialog('enroll'));

$('pin-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const pin = pinInput.value.trim();
  if (!/^[0-9]{4}$/.test(pin)) {
    setPinError('Le code PIN doit avoir 4 chiffres.');
    pinInput.focus();
    return;
  }

  const action = pendingAction;
  pinSubmit.disabled = true;
  try {
    const result = await request(action.url, {
      method: 'POST',
      body: new URLSearchParams({ ...action.data, pin }),
    });
    if (result.status) status = result.status;
    if (!result.ok) {
      setPinError(result.message);
      pinInput.value = '';
      pinInput.focus();
      renderBadge();
      return;
    }
    dialog.close();
    renderBadge();
    if (action.url.endsWith('/enroll')) startEnrollment(status.enroll.seconds_left);
    else showToast(result.message);
  } catch {
    setPinError('Serveur injoignable. Réessayez.');
  } finally {
    pinSubmit.disabled = false;
  }
});

/* ---------- Durée de présence ---------- */

const presenceInput = $('presence-seconds');
const presenceError = $('presence-error');
let presenceTouched = false;

function checkPresence() {
  const text = presenceInput.value.trim();
  const message = `Saisissez un nombre entier entre ${LIMITS.min} et ${LIMITS.max} secondes.`;
  if (!/^[0-9]+$/.test(text)) return message;
  const seconds = Number(text);
  return seconds >= LIMITS.min && seconds <= LIMITS.max ? '' : message;
}

function showPresenceError(message) {
  setText(presenceError, message);
  presenceInput.setAttribute('aria-invalid', String(Boolean(message)));
}

presenceInput.addEventListener('blur', () => {
  presenceTouched = true;
  showPresenceError(checkPresence());
});
presenceInput.addEventListener('input', () => {
  if (presenceTouched) showPresenceError(checkPresence());
});

$('presence-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  presenceTouched = true;
  const error = checkPresence();
  showPresenceError(error);
  if (error) {
    presenceInput.focus();
    return;
  }

  const button = $('presence-submit');
  button.disabled = true;
  try {
    const result = await request('/parametres/presence', {
      method: 'POST',
      body: new URLSearchParams({ seconds: presenceInput.value.trim() }),
    });
    if (result.ok) {
      presenceInput.value = result.seconds;
      showToast(result.message);
    } else {
      showPresenceError(result.message);
    }
  } catch {
    showToast('Serveur injoignable. Réessayez.', true);
  } finally {
    button.disabled = false;
  }
});

/* ---------- Notifications du navigateur ----------
   La permission n'est demandée qu'au clic sur le bouton, jamais automatiquement.
   La notification elle-même est affichée par alert-banner.js. */
function renderNotifications() {
  const state = $('notify-state');
  const button = $('notify-button');
  button.hidden = true;
  if (!AlertBanner.notificationsSupported()) {
    setText(state, "Non disponibles ici : il faut un navigateur récent et une adresse sûre "
      + '(https, ou http://127.0.0.1 sur cet ordinateur).');
  } else if (Notification.permission === 'granted') {
    setText(state, "Activées : une notification s'affiche en cas d'intrusion ou de présence suspecte, "
      + "tant que l'application est ouverte dans un onglet.");
  } else if (Notification.permission === 'denied') {
    setText(state, 'Bloquées par le navigateur. Pour les activer, autorisez les notifications '
      + 'pour ce site dans les réglages du navigateur.');
  } else {
    setText(state, "Recevez une notification du navigateur en cas d'intrusion ou de présence suspecte.");
    button.hidden = false;
  }
}

$('notify-button').addEventListener('click', async () => {
  const permission = await Notification.requestPermission();
  renderNotifications();
  if (permission === 'granted') {
    new Notification('Notifications activées', { body: "Vous serez prévenu en cas d'intrusion ou de présence suspecte." });
  }
});

renderNotifications();

/* ---------- Démarrage ---------- */
renderBadge();
AlertBanner.startPolling(); // bandeau d'alerte (alert-banner.js)
// Page rechargée pendant un mode enregistrement : on le reprend
if (status.enroll.seconds_left > 0) startEnrollment(status.enroll.seconds_left);
