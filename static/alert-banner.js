'use strict';

/* Alertes sur toutes les pages connectées :
   - le bandeau rouge cliquable vers /alerte (zone #ringing de _alert_banner.html) ;
   - le bandeau orange « Présence suspecte » (zone #presence-alert de _presence_banner.html) ;
   - les notifications du navigateur, si l'utilisateur les a autorisées dans les Paramètres.
   Les pages qui lisent déjà /status (accueil, entrée) appellent AlertBanner.update(status) ;
   les autres (historique, paramètres) appellent AlertBanner.startPolling(). */
const AlertBanner = (() => {
  const POLL_INTERVAL = 5000;
  const NOTIFIED_KEY = 'saferoom-alert-notified'; // dernière alerte déjà notifiée
  const SEEN_KEY = 'saferoom-alert-seen'; // dernière alerte dont l'écran a été ouvert
  const PRESENCE_NOTIFIED_KEY = 'saferoom-presence-notified'; // dernière présence notifiée
  const PRESENCE_DISMISSED_KEY = 'saferoom-presence-dismissed'; // dernière présence masquée
  const timeFormat = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', minute: '2-digit' });

  // Identifiant d'une alerte : l'heure de son intrusion
  function alertId(status) {
    return status.ringing_since || 'sans-date';
  }

  function render(status) {
    const region = document.getElementById('ringing');
    if (!region) return;
    if (!status.alarm_ringing) {
      region.replaceChildren();
      return;
    }
    const reason = status.ringing_reason;
    const text = reason ? `Alarme déclenchée : ${reason}` : 'Alarme déclenchée';
    const current = region.querySelector('.ringing-text');
    if (current && current.textContent === text) return; // déjà affiché : pas de nouvelle annonce
    const banner = document.getElementById('ringing-template').content.firstElementChild.cloneNode(true);
    banner.querySelector('.ringing-text').textContent = text;
    region.replaceChildren(banner);
  }

  /* ---------- Notification du navigateur ---------- */

  function notificationsSupported() {
    // Demandent une adresse sûre : http://127.0.0.1 ou localhost conviennent
    return 'Notification' in window && window.isSecureContext;
  }

  // Une seule notification par alerte, même avec plusieurs onglets ou pages ouverts
  function notify(status) {
    if (!status.alarm_ringing || !notificationsSupported()) return;
    if (Notification.permission !== 'granted') return;
    const id = alertId(status);
    if (localStorage.getItem(NOTIFIED_KEY) === id) return;
    localStorage.setItem(NOTIFIED_KEY, id);

    const notification = new Notification('Intrusion détectée', {
      body: status.ringing_reason || "L'alarme sonne.",
      tag: 'saferoom-alerte', // remplace une notification précédente au lieu de s'empiler
      requireInteraction: true,
    });
    notification.addEventListener('click', () => {
      window.focus();
      location.href = '/alerte';
      notification.close();
    });
  }

  /* ---------- Présence suspecte devant la porte (bandeau orange) ---------- */

  function renderPresence(status) {
    const region = document.getElementById('presence-alert');
    if (!region) return;
    const presence = status.presence_alert;
    if (!presence || localStorage.getItem(PRESENCE_DISMISSED_KEY) === String(presence.id)) {
      region.replaceChildren();
      region.dataset.id = '';
      return;
    }
    if (region.dataset.id === String(presence.id)) return; // déjà affiché : pas de nouvelle annonce
    region.dataset.id = String(presence.id);

    const banner = document.getElementById('presence-template').content.firstElementChild.cloneNode(true);
    banner.querySelector('.presence-text').textContent =
      `Présence suspecte devant la porte (${timeFormat.format(new Date(presence.at))})`;
    banner.querySelector('.presence-close').addEventListener('click', () => {
      localStorage.setItem(PRESENCE_DISMISSED_KEY, String(presence.id));
      region.replaceChildren();
      region.dataset.id = '';
    });
    region.replaceChildren(banner);
  }

  // Une seule notification par présence, même avec plusieurs onglets ouverts
  function notifyPresence(status) {
    const presence = status.presence_alert;
    if (!presence || !notificationsSupported() || Notification.permission !== 'granted') return;
    if (localStorage.getItem(PRESENCE_NOTIFIED_KEY) === String(presence.id)) return;
    localStorage.setItem(PRESENCE_NOTIFIED_KEY, String(presence.id));

    const notification = new Notification('Présence suspecte devant la porte', {
      body: presence.details || "Quelqu'un reste devant la porte.",
      tag: 'saferoom-presence',
    });
    notification.addEventListener('click', () => {
      window.focus();
      location.href = '/historique?type=alertes';
      notification.close();
    });
  }

  function update(status) {
    render(status);
    notify(status);
    renderPresence(status);
    notifyPresence(status);
  }

  /* ---------- Lecture de /status (pages qui ne le lisent pas déjà) ---------- */

  let timer;
  async function poll() {
    clearTimeout(timer);
    try {
      const response = await fetch('/status', { cache: 'no-store' });
      if (response.status === 401) {
        location.href = '/login';
        return;
      }
      if (response.ok) update(await response.json());
    } catch {
      // Serveur injoignable : on réessaie au prochain tour
    }
    if (!document.hidden) timer = setTimeout(poll, POLL_INTERVAL);
  }

  function startPolling() {
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) clearTimeout(timer);
      else poll();
    });
    poll();
  }

  // L'écran Alerte a-t-il déjà été ouvert pour cette alerte ? (évite de rediriger en boucle)
  function wasSeen(status) {
    return localStorage.getItem(SEEN_KEY) === alertId(status);
  }

  function markSeen(status) {
    localStorage.setItem(SEEN_KEY, alertId(status));
  }

  /* ---------- Délai avant de pouvoir arrêter l'alarme ----------
     Une alarme déclenchée sonne au moins 5 secondes (status.stop_available_in).
     Pendant ce délai, le bouton est désactivé et affiche « Disponible dans 3 s »,
     puis il reprend son texte et redevient actif. */
  const holds = new Map(); // bouton -> { deadline, text, timer }

  function release(button) {
    const hold = holds.get(button);
    if (!hold) return;
    clearInterval(hold.timer);
    holds.delete(button);
    button.disabled = false;
    button.textContent = hold.text;
  }

  // seconds : temps restant (0 = bouton disponible). readyText : texte du bouton ensuite.
  function holdButton(button, readyText, seconds) {
    if (!(seconds > 0)) {
      release(button);
      return;
    }
    const deadline = Date.now() + seconds * 1000;
    const existing = holds.get(button);
    if (existing) {
      existing.deadline = deadline; // recalé sur la dernière réponse du serveur
      return;
    }
    const hold = { deadline, text: readyText };
    holds.set(button, hold);
    button.disabled = true;
    const tick = () => {
      const left = Math.ceil((hold.deadline - Date.now()) / 1000);
      if (left <= 0) release(button);
      else button.textContent = `Disponible dans ${left} s`;
    };
    hold.timer = setInterval(tick, 250);
    tick();
  }

  // Secondes d'attente d'après /status (0 si l'alarme ne sonne pas)
  function stopWait(status) {
    return status.alarm_ringing ? status.stop_available_in || 0 : 0;
  }

  function isHeld(button) {
    return holds.has(button);
  }

  return {
    update, startPolling, alertId, wasSeen, markSeen, notificationsSupported,
    holdButton, stopWait, isHeld,
  };
})();
