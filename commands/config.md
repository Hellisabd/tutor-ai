---
description: Modifie les réglages de tuteur-ia pour ce projet (date limite, lignes, quota, horaires)
allowed-tools: Bash(python3:*), AskUserQuestion
---

Réglages actuels :
!`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tuteur.py" config --project "${CLAUDE_PROJECT_DIR}"`

Suis exactement ces étapes, sans écrire de fichier toi-même :

1. Demande à l'utilisateur, avec AskUserQuestion (choix multiple), quels réglages il veut modifier :
   date limite, nombre maximum de lignes supprimées (5 à 50), prompts par jour,
   heure du test quotidien (0 à 23), temps pour réécrire (5 à 120 minutes).

2. Pour chaque réglage choisi, demande la nouvelle valeur avec AskUserQuestion
   (4 questions maximum par appel). Convertis une date en AAAA-MM-JJ à partir de la date du jour ci-dessus.

3. Lance avec Bash, en ne passant que les réglages modifiés :
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tuteur.py" config --project "${CLAUDE_PROJECT_DIR}" [--deadline AAAA-MM-JJ] [--max-lines N] [--quota N] [--test-hour H] [--time-limit M]`

4. Affiche son résultat tel quel. S'il refuse des réglages, repose seulement les questions concernées et relance.
