'use strict';

/* Affichage des événements, commun à l'accueil (home.js) et à l'historique (historique.js).
   Les dates arrivent en UTC (format ISO avec « Z ») et s'affichent en heure locale.
   Tout est rangé dans l'objet EventsUI, pour ne pas mélanger les noms des deux écrans. */
const EventsUI = (() => {
  const timeFormat = new Intl.DateTimeFormat('fr-FR', { hour: '2-digit', minute: '2-digit' });
  const dayFormat = new Intl.DateTimeFormat('fr-FR', { day: 'numeric', month: 'short' });
  const dayYearFormat = new Intl.DateTimeFormat('fr-FR', { day: 'numeric', month: 'short', year: 'numeric' });

  // Types dont l'accueil montre aussi le détail (« porte ouverte (simulée) », « Badge désactivé »…)
  const DETAIL_TYPES = new Set(['app_entry', 'badge_entry', 'settings_change']);

  // Icônes de l'historique (traits, comme les autres icônes de l'app)
  const ICONS = {
    badge_entry: '<rect x="3.5" y="6" width="17" height="12" rx="2"/><path d="M7 10h4M7 14h7"/>',
    app_entry: '<rect x="7" y="2.5" width="10" height="19" rx="2"/><path d="M11 18.5h2"/>',
    alarm_on: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5v-3a4 4 0 0 1 8 0v3"/>',
    alarm_off: '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5v-3a4 4 0 0 1 7.6-1.7"/>',
    intrusion: '<path d="M10.3 3.9 2.6 17.5A2 2 0 0 0 4.3 20.5h15.4a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4.5M12 17h.01"/>',
    suspicious_presence: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="3"/>',
    settings_change: '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
  };

  function startOfDay(date) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate());
  }

  // 0 = aujourd'hui, 1 = hier…
  function daysAgo(date) {
    return Math.round((startOfDay(new Date()) - startOfDay(date)) / 86400000);
  }

  // Heure seule : « 14:05 »
  function formatTime(iso) {
    return timeFormat.format(new Date(iso));
  }

  // Titre d'un jour : « Aujourd'hui », « Hier », « 12 déc. » (avec l'année si ce n'est pas l'année en cours)
  function dayLabel(iso) {
    const date = new Date(iso);
    const days = daysAgo(date);
    if (days === 0) return "Aujourd'hui";
    if (days === 1) return 'Hier';
    if (date.getFullYear() !== new Date().getFullYear()) return dayYearFormat.format(date);
    return dayFormat.format(date);
  }

  // Clé du jour local, pour regrouper les événements : « 2026-12-13 »
  function dayKey(iso) {
    const date = new Date(iso);
    return `${date.getFullYear()}-${date.getMonth() + 1}-${date.getDate()}`;
  }

  // Date courte de l'accueil : « 14:05 », « Hier, 14:05 », « 12 déc., 14:05 »
  function formatDate(iso) {
    const time = formatTime(iso);
    const days = daysAgo(new Date(iso));
    if (days === 0) return time;
    if (days === 1) return `Hier, ${time}`;
    return `${dayLabel(iso)}, ${time}`;
  }

  // Ligne sous le libellé. Intrusion : jamais « par [nom] » (cela laisserait croire
  // que l'utilisateur est l'intrus). allDetails : l'historique montre tous les détails,
  // l'accueil seulement ceux des entrées et des événements sans utilisateur.
  function detailText(event, { allDetails = false } = {}) {
    const showUser = event.user && event.type !== 'intrusion';
    const parts = [showUser && `par ${event.user}`];
    if (allDetails || !showUser || DETAIL_TYPES.has(event.type)) parts.push(event.details);
    return parts.filter(Boolean).join(' · ');
  }

  // Un élément <li> de liste d'événements.
  // icon : icône du type (historique) au lieu de la pastille (accueil).
  function createItem(event, { icon = false, allDetails = false, timeText } = {}) {
    const item = document.createElement('li');
    item.dataset.type = event.type;

    const marker = document.createElement('span');
    marker.setAttribute('aria-hidden', 'true');
    if (icon) {
      marker.className = 'event-icon';
      marker.innerHTML = `<svg viewBox="0 0 24 24">${ICONS[event.type] || ''}</svg>`; // textes fixes ci-dessus
    } else {
      marker.className = 'dot';
    }

    const text = document.createElement('div');
    text.className = 'event-text';
    const label = document.createElement('p');
    label.className = 'event-label';
    label.textContent = event.label;
    text.append(label);

    const detail = detailText(event, { allDetails });
    if (detail) {
      const small = document.createElement('p');
      small.className = 'event-detail';
      small.textContent = detail;
      text.append(small);
    }

    const time = document.createElement('time');
    time.dateTime = event.at;
    time.textContent = timeText ? timeText(event.at) : formatDate(event.at);

    item.append(marker, text, time);
    return item;
  }

  return { formatDate, formatTime, dayLabel, dayKey, createItem };
})();
