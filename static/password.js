'use strict';

// Écrans « Mot de passe oublié » et « Nouveau mot de passe ».
// Règles et contrôles communs : forms.js (objet Forms), chargé avant ce fichier.

Forms.setupPasswordToggles();

const forgotForm = document.getElementById('forgot-form');
if (forgotForm) {
  Forms.setupForm(forgotForm, { 'forgot-email': Forms.checkEmail });
}

const resetForm = document.getElementById('reset-form');
if (resetForm) {
  // Mêmes règles et même indicateur de force qu'à l'inscription
  Forms.setupForm(resetForm, {
    'reset-password': Forms.checkNewPassword,
    'reset-password-confirm': Forms.matches(
      'reset-password', 'Confirmez votre mot de passe.', 'Les mots de passe ne sont pas identiques.'),
  });
  Forms.setupStrength('reset-password');
}
