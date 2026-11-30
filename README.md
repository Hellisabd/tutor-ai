# tuteur-ia

Plugin Claude Code qui impose un cadre d'apprentissage pour limiter l'usage de l'IA : un quota de prompts par jour, une IA qui explique mais n'écrit pas le code, et un test quotidien où l'on doit réécrire un bloc de son propre code supprimé. Il s'inspire d'une méthode de tutorat pour rester maître de son code malgré l'IA. Tout est inactif tant que le projet n'a pas été activé.

## Installation

```
/plugin marketplace add Hellisabd/tutor-ai
/plugin install tuteur@tuteur-ia
```

Le dépôt est privé : il faut avoir configuré l'accès git (SSH ou token) sur la machine.

## Activation

Dans un projet git, lance `/tuteur:on`. La première fois, Claude te pose les questions de configuration du projet : **date limite** (obligatoire), nombre maximum de lignes supprimées (5 à 50), prompts par jour, heure du test quotidien et temps pour réécrire. Ces réglages sont propres au projet et stockés dans `~/.tuteur/<id>/project.json`, jamais dans ton dépôt. Après la date limite, plus aucun test de réécriture ne se lance ; le quota et l'interdiction d'écrire du code restent actifs jusqu'à `/tuteur:off`.

L'activation crée un fichier `.tuteur` à la racine et l'ajoute au `.gitignore`. `/tuteur:off` le supprime (l'entrée `.gitignore` reste).

## Commandes

| Commande | Effet |
|---|---|
| `/tuteur:on` | Configure (au premier lancement) puis active tuteur-ia dans le projet (refusé hors dépôt git) |
| `/tuteur:config` | Modifie les réglages du projet (date limite, lignes, quota, horaires) |
| `/tuteur:off` | Désactive tuteur-ia dans le projet |
| `/tuteur:test` | Lance le test de réécriture du jour |
| `/tuteur:done` | Termine le test en cours et l'évalue |
| `/tuteur:absent` | Déclare une absence : pas de test aujourd'hui (un échec déjà enregistré reste valable) |
| `/tuteur:status` | Quota, état du test, blocage et journal du jour |

## Configuration

Les réglages d'un projet se font avec `/tuteur:on` puis `/tuteur:config`. Ils priment sur le fichier optionnel `~/.tuteur/config.json`, qui fixe les valeurs par défaut de tous tes projets (les clés absentes gardent leur valeur par défaut) :

```json
{
  "quota": 10,
  "test_hour": 14,
  "min_lines": 5,
  "max_lines": 15,
  "pass_ratio": 0.8,
  "time_limit_min": 30
}
```

## Le test quotidien

À partir de `test_hour` (14 h), le premier prompt ou la première session du jour lance le test. Un bloc de 5 à 15 lignes, écrit par toi (d'après `git blame` et ton `git config user.email`), est supprimé d'un fichier et remplacé par un marqueur `TUTEUR`. Tu dois le réécrire sans IA, puis lancer `/tuteur:done`.

- Réussite : au moins 80 % de ressemblance avec l'original, en 30 minutes maximum.
- Échec : l'IA est bloquée jusqu'à minuit.
- Pendant le test, l'IA est refusée, sauf les commandes `/tuteur:*`.

## Restrictions des hooks

Quand le projet est activé :

- l'IA ne peut pas modifier de fichiers (Edit, Write, NotebookEdit, commandes Bash qui écrivent) ;
- la lecture de PDF (énoncés) est refusée ;
- le quota de prompts quotidien est appliqué ;
- les règles d'usage sont injectées au début de chaque session.

## Limites

Le plugin fonctionne sur l'honneur : un `git checkout` du bloc supprimé, la modification du code hors de Claude Code, ou simplement ne pas ouvrir Claude, le contournent. Il aide à tenir un cadre, il ne l'impose pas de force.

## Utilisation directe de la CLI

```
python3 <plugin>/scripts/tuteur.py status
```

Sous-commandes : `on`, `off`, `test`, `done`, `absent`, `status`, `hook NAME`. Option `--project DIR` (par défaut `$CLAUDE_PROJECT_DIR` ou le dossier courant).

## Mises à jour

**Automatiques** : dans Claude Code, `/plugin` → onglet **Marketplaces** → `tuteur-ia` → **Enable auto-update** (désactivé par défaut pour les marketplaces tierces). Claude Code vérifie alors les mises à jour au démarrage de chaque session ; la nouvelle version est chargée à la session suivante (ou tout de suite avec `/reload-plugins`).

**Pour publier** : le champ `version` de `.claude-plugin/plugin.json` doit être incrémenté à chaque modification publiée : sans cela, les utilisateurs ne reçoivent pas les mises à jour (`/plugin update`).

## Tests

```
python3 -m unittest discover -s tests -v
```
