# tuteur-ia — design

Plugin Claude Code qui applique, projet par projet, le cadre d'apprentissage
avec l'IA défini pour la promo (document « Cadre d'apprentissage avec l'IA —
proposition promo »). Premier usage : Basile le teste seul sur un projet en
cours, avant de le proposer à son encadrant puis à la promo.

## Pourquoi

L'école n'a pas défini de cadre sur l'IA ; les notes ne distinguent plus ce
qu'on maîtrise de ce qu'on a délégué. Principe : « tu connais ton code ou tu
le refais ». Règles strictes, justes, individuelles, sur l'honneur
(machines perso), jamais pendant une évaluation.

## Objectifs

- Portable : installé une fois, activé par projet, rien de commité dans le projet.
- Appliquer : quota de prompts, pas de code écrit par Claude, pas d'énoncé
  copié/PDF, test quotidien de réécriture, perte de l'IA en cas d'échec.
- Tout journaliser (transparence).

## Non-objectifs

- Empêcher la triche déterminée (git checkout, ne pas ouvrir Claude) :
  impossible sur machine perso, assumé.
- Gérer la promo (multi-utilisateur, partage de journal) : plus tard.

## Approches considérées

- A. Dossier `.claude/` copié dans chaque projet : simple, mais à recopier,
  à gitignorer, mises à jour manuelles.
- **B. Plugin Claude Code dans son repo GitHub privé `tuteur-ia` (choisi)** :
  installé une fois, activé par un marqueur `.tuteur` gitignoré, mises à jour
  centralisées, partageable tel quel.
- C. Config globale `~/.claude` : s'applique à tous les projets, trop large.

## Décisions de Basile

- Repo `tuteur-ia`, privé.
- Test : suppression dans le vrai code, pas de filet (l'original est gardé
  uniquement pour le score). Bloc logique (corps de fonction, boucle, if) de
  5 à 15 lignes, dans le code écrit par la personne.
- Tous langages (ex. Docker) : pas seulement C/C++.
- Non résolu en 30 min → IA bloquée jusqu'à la fin de la journée, pour la
  personne seule.
- Bypass malade/absent, déclaratif, journalisé.
- Aide entre pairs libre.

## Comportement

Commandes (`/tuteur:<nom>`) : `on`, `off`, `test`, `done`, `absent`, `status`.

Hooks, actifs seulement si `.tuteur` existe à la racine du projet :
- SessionStart : injecte les règles du tuteur (ne lance plus le test depuis la
  0.5.1 : il attend le premier prompt après l'heure).
- UserPromptSubmit : lance le test du jour si l'heure est passée ; refuse le
  prompt si test en cours, IA bloquée, ou quota atteint ; sinon le compte et
  le journalise.
- PreToolUse : refuse Edit/Write/NotebookEdit, la lecture de PDF, et les
  commandes Bash qui écrivent des fichiers (heuristique).

Test de réécriture :
1. Choisir au hasard un fichier suivi par git, hors fichiers générés,
   binaires, lockfiles, puis un bloc de 5 à 15 lignes dont toutes les lignes
   sont attribuées à l'utilisateur par `git blame`.
   Découpage : accolades (C, C++, JS, TS, Go, Rust, Java, C#, PHP…),
   indentation (Python, YAML), paragraphes entre lignes vides (tout le reste :
   Dockerfile, shell, Makefile, config).
2. Remplacer le bloc par une ligne repère, sauver l'original dans
   `~/.tuteur/`, hors du repo.
3. `/tuteur:done` : score = similarité des lignes réécrites avec l'original.
   Réussi si score ≥ 80 % et moins de 30 min. Sinon IA bloquée jusqu'à minuit.
4. `/tuteur:absent` : annule le test du jour, restaure le code, journalise.

## Mes choix (à corriger si besoin)

- Quota par défaut 10 prompts/jour, test à 14 h ; modifiables dans
  `~/.tuteur/config.json`.
- Python 3 stdlib + git uniquement, aucune dépendance.
- Score : `difflib.SequenceMatcher` sur les lignes sans espaces de début/fin.
- « Résolu » = score ≥ 80 % (critère de Basile).

## Laissé au builder

Format exact des fichiers d'état et du journal, messages (en français),
heuristique Bash d'écriture.
