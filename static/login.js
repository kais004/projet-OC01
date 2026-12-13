'use strict';

const $ = (id) => document.getElementById(id);

/* ---------- Bascule Connexion / Inscription ----------
   Les liens changent la fin de l'adresse (#inscription ou #connexion),
   ce qui permet aussi d'utiliser le bouton Retour du navigateur. */
const panels = {
  connexion: {
    form: $('login-form'),
    title: 'Connexion – SafeRoom',
    subtitle: 'Connectez-vous pour gérer votre alarme',
  },
  inscription: {
    form: $('signup-form'),
    title: 'Inscription – SafeRoom',
    subtitle: 'Créez votre compte en une minute',
  },
};

function showCurrentPanel() {
  // Par défaut : la connexion, sauf si Flask a renvoyé une erreur d'inscription
  const defaultName = $('signup-error').textContent ? 'inscription' : 'connexion';
  const hash = location.hash.slice(1);
  const name = Object.hasOwn(panels, hash) ? hash : defaultName;

  for (const key of Object.keys(panels)) {
    panels[key].form.hidden = key !== name;
  }
  document.title = panels[name].title;
  $('subtitle').textContent = panels[name].subtitle;
  return panels[name].form;
}

window.addEventListener('hashchange', () => {
  const form = showCurrentPanel();
  form.focus({ preventScroll: true });
  window.scrollTo(0, 0);

  // Transition douce, sauf si l'utilisateur a désactivé les animations
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
    document.querySelector('.login').animate(
      [{ opacity: 0, transform: 'translateY(12px)' }, { opacity: 1, transform: 'none' }],
      { duration: 350, easing: 'ease-out' },
    );
  }
});

showCurrentPanel();

/* ---------- Contrôles de saisie ----------
   Règles, bouton œil, indicateur de force et contrôle des formulaires :
   fonctions communes dans forms.js (objet Forms), chargé avant ce fichier. */
Forms.setupPasswordToggles();

Forms.setupForm($('login-form'), {
  'email': Forms.checkEmail,
  'password': Forms.checkLoginPassword,
});

Forms.setupForm($('signup-form'), {
  'signup-name': Forms.checkName,
  'signup-email': Forms.checkEmail,
  'signup-password': Forms.checkNewPassword,
  'signup-password-confirm': Forms.matches(
    'signup-password', 'Confirmez votre mot de passe.', 'Les mots de passe ne sont pas identiques.'),
  'signup-pin': Forms.checkPin,
  'signup-pin-confirm': Forms.matches(
    'signup-pin', 'Confirmez votre code PIN.', 'Les codes PIN ne sont pas identiques.'),
});

Forms.setupStrength('signup-password');
