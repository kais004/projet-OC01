'use strict';

/* Contrôles de saisie communs, mêmes règles que validation.py côté serveur.
   Utilisés par login.js (connexion, inscription) et password.js
   (mot de passe oublié, nouveau mot de passe).
   Tout est rangé dans l'objet Forms, pour ne pas mélanger les noms des écrans. */
const Forms = (() => {
  const byId = (id) => document.getElementById(id);

  /* ---------- Règles ----------
     Chaque règle renvoie un message d'erreur, ou '' si la valeur est correcte. */
  function checkName(value) {
    if (!value) return 'Saisissez votre nom.';
    if (!/^[\p{L}\p{M} -]+$/u.test(value) || !/\p{L}/u.test(value)) {
      return 'Lettres, espaces et tirets uniquement.';
    }
    if (value.length < 2) return 'Le nom doit avoir au moins 2 caractères.';
    if (value.length > 50) return 'Le nom ne doit pas dépasser 50 caractères.';
    return '';
  }

  function checkEmail(value, input) {
    if (!value) return 'Saisissez votre email.';
    // Le navigateur accepte « nom@exemple » : on exige aussi un point après le @
    if (input.validity.typeMismatch || !/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(value)) {
      return 'Email non valide. Exemple : nom@exemple.com';
    }
    return '';
  }

  function checkLoginPassword(value) {
    return value ? '' : 'Saisissez votre mot de passe.';
  }

  function checkNewPassword(value) {
    if (!value) return 'Choisissez un mot de passe.';
    if (value.length < 8) return 'Utilisez au moins 8 caractères.';
    if (!/\p{Lu}/u.test(value)) return 'Ajoutez au moins 1 majuscule.';
    if (!/\p{Ll}/u.test(value)) return 'Ajoutez au moins 1 minuscule.';
    if (!/[0-9]/.test(value)) return 'Ajoutez au moins 1 chiffre.';
    if (!/[^\p{L}\p{M}\p{N}\s]/u.test(value)) return 'Ajoutez au moins 1 caractère spécial.';
    return '';
  }

  function checkPin(value) {
    if (!value) return 'Choisissez un code PIN.';
    return /^[0-9]{4}$/.test(value) ? '' : 'Le code PIN doit avoir 4 chiffres.';
  }

  // Règle de confirmation : la valeur doit être identique à celle d'un autre champ
  function matches(otherId, emptyMessage, mismatchMessage) {
    return (value) => {
      if (!value) return emptyMessage;
      return value === byId(otherId).value.trim() ? '' : mismatchMessage;
    };
  }

  /* ---------- Afficher / masquer les mots de passe et les PIN ----------
     Un bouton œil est ajouté dans chaque <div class="password" data-secret="…">. */
  const EYE_ICON = `
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z"/>
      <circle cx="12" cy="12" r="3"/>
      <path class="slash" d="M4 4l16 16"/>
    </svg>`;

  function setupPasswordToggles() {
    for (const wrapper of document.querySelectorAll('.password')) {
      const input = wrapper.querySelector('input');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'toggle';
      button.innerHTML = EYE_ICON;
      button.setAttribute('aria-controls', input.id);
      button.setAttribute('aria-label', `Afficher ${wrapper.dataset.secret}`);

      // Garde le curseur dans le champ quand on clique sur l'œil
      button.addEventListener('mousedown', (event) => event.preventDefault());

      button.addEventListener('click', () => {
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        button.classList.toggle('is-visible', show);
        button.setAttribute('aria-label', `${show ? 'Masquer' : 'Afficher'} ${wrapper.dataset.secret}`);
      });

      wrapper.append(button);
    }
  }

  /* ---------- Indicateur de force (éléments #strength et #strength-text) ----------
     Faible : une règle n'est pas respectée. Moyen : toutes le sont.
     Fort : toutes le sont, avec 12 caractères ou plus. */
  function setupStrength(passwordId) {
    const input = byId(passwordId);
    const update = () => {
      const value = input.value.trim();
      let level = '';
      let text = '';
      if (value) {
        if (checkNewPassword(value)) [level, text] = ['weak', 'Force : faible'];
        else if (value.length < 12) [level, text] = ['medium', 'Force : moyen'];
        else [level, text] = ['strong', 'Force : fort'];
      }
      byId('strength').dataset.level = level;
      // Ne réécrit le texte que s'il change, pour ne pas faire répéter le lecteur d'écran
      if (byId('strength-text').textContent !== text) byId('strength-text').textContent = text;
    };
    input.addEventListener('input', update);
    update();
  }

  /* ---------- Contrôle d'un formulaire ----------
     rules : { idDuChamp: règle }. Le message s'affiche dans #idDuChamp-error,
     à la sortie du champ puis en temps réel. L'envoi est bloqué tant qu'un champ
     est invalide, et le bouton est désactivé après le clic. */
  function setupForm(form, rules) {
    const button = form.querySelector('.submit');
    const buttonText = button.textContent;
    const touched = new Set(); // champs déjà quittés une fois

    // Les messages de ce script remplacent les bulles du navigateur
    form.noValidate = true;

    function validate(input) {
      const message = rules[input.id](input.value.trim(), input);
      const errorElement = byId(`${input.id}-error`);
      if (errorElement.textContent !== message) errorElement.textContent = message;
      // Le CSS colore la bordure d'après cet attribut
      input.setAttribute('aria-invalid', String(message !== ''));
      return message === '';
    }

    function trim(input) {
      const trimmed = input.value.trim();
      if (input.value !== trimmed) input.value = trimmed;
    }

    const inputs = Object.keys(rules).map(byId);

    for (const input of inputs) {
      input.addEventListener('blur', () => {
        trim(input);
        touched.add(input.id);
        validate(input);
      });

      input.addEventListener('input', () => {
        if (input.inputMode === 'numeric') {
          const digits = input.value.replace(/\D/g, '').slice(0, 4);
          if (input.value !== digits) input.value = digits;
        }
        // On revérifie tous les champs déjà quittés : modifier le mot de passe
        // ou le PIN change aussi le résultat de sa confirmation
        touched.forEach((id) => validate(byId(id)));
      });
    }

    form.addEventListener('submit', (event) => {
      inputs.forEach((input) => {
        trim(input);
        touched.add(input.id);
      });
      const invalid = inputs.filter((input) => !validate(input));

      if (invalid.length > 0) {
        event.preventDefault();
        invalid[0].focus();
        return;
      }
      button.disabled = true;
      button.textContent = button.dataset.loading;
    });

    // Réactive le bouton si l'on revient sur la page avec le bouton Retour
    window.addEventListener('pageshow', () => {
      button.disabled = false;
      button.textContent = buttonText;
    });
  }

  return {
    checkName, checkEmail, checkLoginPassword, checkNewPassword, checkPin, matches,
    setupPasswordToggles, setupStrength, setupForm,
  };
})();
