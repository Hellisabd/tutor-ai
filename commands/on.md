---
description: Active tuteur-ia dans le projet courant (configuration au premier lancement)
allowed-tools: Bash(python3:*), AskUserQuestion
---

État du projet :
!`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tuteur.py" config --project "${CLAUDE_PROJECT_DIR}"`

Suis exactement ces étapes, sans écrire de fichier toi-même :

1. Si l'état ci-dessus dit « Projet : configuré. », lance avec Bash :
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tuteur.py" on --project "${CLAUDE_PROJECT_DIR}"`
   puis affiche son résultat tel quel et arrête-toi.

2. Sinon, pose à l'utilisateur ces questions de configuration avec AskUserQuestion
   (4 questions maximum par appel : fais un second appel pour la dernière) :
   - Date limite du projet (obligatoire) : propose « Dans 1 semaine », « Dans 2 semaines »,
     « Dans 1 mois » ; l'utilisateur peut taper une date. Convertis la réponse en AAAA-MM-JJ
     à partir de la date du jour indiquée ci-dessus.
   - Nombre maximum de lignes supprimées par test : 10, 15 (défaut), 25 (entre 5 et 50).
   - Nombre de prompts par jour : 5, 10 (défaut), 20.
   - Heure du test quotidien : 10 h, 14 h (défaut), 17 h.
   - Temps pour réécrire le bloc : 20, 30 (défaut), 45 minutes.

3. Lance ensuite avec Bash, avec les valeurs choisies :
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tuteur.py" on --project "${CLAUDE_PROJECT_DIR}" --deadline AAAA-MM-JJ --max-lines N --quota N --test-hour H --time-limit M`

4. Affiche son résultat tel quel. S'il refuse des réglages, repose seulement les questions concernées et relance.
