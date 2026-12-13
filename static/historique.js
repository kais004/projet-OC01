'use strict';

// Écran Historique. Dates, libellés et lignes d'événements : fonctions communes
// dans events.js (EventsUI), chargé avant ce fichier.
const $ = (id) => document.getElementById(id);

const form = $('filters');
const list = $('history-days'); // un groupe par jour
const message = $('history-message');
const moreButton = $('more-button');

let page = 0;            // dernière page affichée
let requestNumber = 0;   // une réponse d'un ancien filtre est ignorée
let shownIds = new Set(); // évite un doublon si un événement arrive entre deux pages
let lastDayKey = null;   // jour du dernier groupe affiché
let lastDayList = null;

function setMessage(text) {
  if (message.textContent !== text) message.textContent = text;
}

function currentFilters() {
  const data = new FormData(form);
  return { type: data.get('type'), periode: data.get('periode') };
}

// Ajoute des événements, regroupés par jour (« Aujourd'hui », « Hier », « 12 déc. »…)
function append(events) {
  for (const event of events) {
    if (shownIds.has(event.id)) continue;
    shownIds.add(event.id);

    const key = EventsUI.dayKey(event.at);
    if (key !== lastDayKey) {
      const section = document.createElement('section');
      section.className = 'day';
      const title = document.createElement('h2');
      title.className = 'day-title';
      title.textContent = EventsUI.dayLabel(event.at);
      const ul = document.createElement('ul');
      ul.className = 'event-list history-list';
      section.append(title, ul);
      list.append(section);
      lastDayKey = key;
      lastDayList = ul;
    }

    lastDayList.append(EventsUI.createItem(event, {
      icon: true,
      allDetails: true,
      timeText: EventsUI.formatTime, // le jour est déjà dans le titre du groupe
    }));
  }
}

async function load({ reset = false } = {}) {
  const number = ++requestNumber;
  if (reset) {
    page = 0;
    shownIds = new Set();
    lastDayKey = null;
    lastDayList = null;
    list.replaceChildren();
    moreButton.hidden = true;
  }

  setMessage('Chargement…');
  moreButton.disabled = true;
  list.setAttribute('aria-busy', 'true');

  try {
    const params = new URLSearchParams({ ...currentFilters(), page: page + 1 });
    const response = await fetch(`/historique/data?${params}`, { cache: 'no-store' });
    if (response.status === 401) {
      location.href = '/login'; // session expirée
      return;
    }
    if (!response.ok) throw new Error(response.statusText);
    const data = await response.json();
    if (number !== requestNumber) return; // le filtre a changé pendant le chargement

    page = data.page;
    append(data.events);
    moreButton.textContent = 'Voir plus';
    moreButton.hidden = !data.has_more;
    setMessage(shownIds.size === 0 ? 'Aucun événement' : '');
  } catch {
    if (number !== requestNumber) return;
    setMessage("Impossible de charger l'historique. Vérifiez la connexion.");
    moreButton.textContent = 'Réessayer';
    moreButton.hidden = false;
  } finally {
    if (number === requestNumber) {
      moreButton.disabled = false;
      list.removeAttribute('aria-busy');
    }
  }
}

// Changement de filtre : nouvelle liste, et filtres gardés dans l'adresse
form.addEventListener('change', () => {
  const params = new URLSearchParams(currentFilters());
  history.replaceState(null, '', `?${params}`);
  load({ reset: true });
});
form.addEventListener('submit', (event) => event.preventDefault());

moreButton.addEventListener('click', () => load());

load({ reset: true });
AlertBanner.startPolling(); // bandeau d'alerte (alert-banner.js)
