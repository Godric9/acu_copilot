# ACU — Assistant Copilot Unit

Agent qui aide les assistants d'une piscine de C à traiter les tickets des élèves : il localise le bug à partir du code et de la trace de la moulinette, puis rédige un brouillon de réponse fait d'indices, jamais de la correction. Un assistant humain valide chaque brouillon avant l'envoi.

Projet étudiant (EPITA SCIA, module agentique). Non affilié aux ACU ni à l'EPITA. Toutes les données sont synthétiques, et l'inférence est strictement locale (Ollama).

Équipe : Godric Bouteloup, Damien Duthou, Kim Tayant-Serrat.

Démonstration filmée : [vidéo sur Google Drive](https://drive.google.com/file/d/1aOydBSQrvC6fviJg9_6q8GPn-YLWczp-/view?usp=sharing).

Rapport : [rapport/rapport.pdf](rapport/rapport.pdf), avec la partie vie privée et RGPD. Slides de soutenance : [PDF](slides/slides.pdf) et [version animée](slides/slides.html), à télécharger puis à ouvrir dans un navigateur.

## Architecture

Le traitement d'un ticket est un graphe LangGraph. Le schéma montre la variante complète, `memory`.

```mermaid
flowchart TD
    lecture[Lecture du ticket] --> formelles[Nétiquette, règles formelles]
    formelles -->|règle enfreinte| rejet[Rejet motivé]
    formelles -->|conforme| floues[Nétiquette, règles floues]
    floues --> classement[Classification en problèmes]
    classement --> plan[Planification]
    plan --> etape[Étape du plan : compiler, tester, diagnostiquer]
    etape -->|étape suivante| etape
    plan -->|rien à déboguer| rappel[Rappel de cas validés]
    etape -->|plan fini| rappel
    rappel --> redaction[Rédaction du brouillon]
    redaction --> critique[Critique]
    critique -->|refusé, 2 fois au plus| redaction
    critique --> validation[Validation par l'assistant]
    validation --> ecriture[Écriture finale]

    classDef modele fill:#dcebfd,stroke:#257de0,color:#191919
    classDef humain fill:#fde6d8,stroke:#f47230,color:#191919
    class floues,classement,plan,etape,redaction,critique modele
    class validation humain
```

En bleu, les étapes qui appellent le modèle. En orange, la décision humaine. Le reste est du code sans modèle.

| Variante | Motif ajouté à la précédente | Fichiers dans `src/acu` |
|---|---|---|
| `base` | garde-fous, sorties structurées, validation humaine | `graph.py`, `netiquette.py`, `model.py` |
| `tools` | exécution du code de l'élève | `nodes/investigate.py`, `tools.py` |
| `critique` | relecture et révision du brouillon | `nodes/critique.py`, `leak.py` |
| `planner` | planificateur et exécutant | `nodes/plan.py` |
| `memory` | mémoire à long terme | `nodes/recall.py`, `memory.py` |

Docker Compose lance ces services :

- `app` traite les tickets et les campagnes en ligne de commande ; `web` est le site de validation. Ils partagent la même image.
- `sandbox` compile et exécute le code de l'élève. Ce conteneur n'a pas de réseau : `app` et `web` l'appellent en MCP par un socket Unix.
- Ollama sert `qwen3:8b` et `llama3.2`, sur la machine hôte (Mac) ou dans un conteneur (Linux).

## Prérequis

- Docker et Docker Compose
- Sur Mac : [Ollama](https://ollama.com) installé sur la machine, avec les modèles `qwen3:8b` et `llama3.2` (secours)

## Lancer sur Mac

Le conteneur utilise l'Ollama de la machine hôte (les GPU Apple ne sont pas accessibles depuis Docker).

```bash
ollama pull qwen3:8b && ollama pull llama3.2
mkdir -p runs
docker compose build
docker compose up app
```

## Lancer sur Linux

Ollama tourne dans un conteneur (profil `linux`). Le premier lancement télécharge les deux modèles, environ 7 Go.

```bash
mkdir -p runs
docker compose --profile linux up -d ollama
docker compose exec ollama ollama pull qwen3:8b
docker compose exec ollama ollama pull llama3.2
OLLAMA_HOST=http://ollama:11434 docker compose up app
```

Le service Ollama tourne sur CPU par défaut : un Diagnostic peut alors prendre plusieurs minutes. Si des appels dépassent le délai, l'augmenter : `ACU_TIMEOUT_S=1200 docker compose up app`.

## Traiter un autre Ticket

Un Ticket est un mail au format `.eml`. Les fichiers `.c` et la `trace.xml` sont en pièces jointes quand la question porte sur le code ou la trace (voir `data/exemples/T-001.eml`) ; une question de notation peut n'avoir aucune pièce jointe. Son identifiant est le nom du fichier.

La nétiquette est vérifiée avant tout appel au modèle. `data/exemples/T-002.eml` ne la respecte pas : il produit un `rejection.md` au lieu d'un brouillon.

```bash
docker compose run --rm app process data/exemples/T-001.eml --variant base --run 2
docker compose run --rm app process data/exemples/T-002.eml
```

## Valider le brouillon

Le traitement s'arrête avant le brouillon final et affiche l'écran de validation. Un assistant reprend ensuite le ticket avec une décision (mêmes `--variant`, `--run` et `--out` que pour `process`) :

```bash
docker compose run --rm app review T-001                                # revoir l'écran de validation
docker compose run --rm app review T-001 --approve                      # valider
docker compose run --rm app review T-001 --edit runs/reponse.md         # remplacer par ce texte
docker compose run --rm app review T-001 --reject "mauvaise fonction"   # rejeter : rien à envoyer
```

Avec Docker, le fichier de `--edit` doit être dans `runs/`, le dossier partagé avec le conteneur. `process --auto-approve` valide sans relecture humaine : c'est réservé aux campagnes d'évaluation.

## Mesurer l'agent

Une campagne traite tous les tickets annotés d'un dossier, plusieurs fois, sans relecture humaine, puis compare les résultats à la vérité. Le modèle doit tourner comme pour `process`.

```bash
docker compose run --rm app campaign data/tickets --runs 3 --out runs/campagne
```

`data/tickets` (37 tickets) sert à mesurer. `data/dev` (32 tickets) sert à régler les prompts : régler sur les tickets de mesure fausserait les résultats.

Chaque `<id>.eml` a son annotation `<id>.json` : soit les règles de nétiquette enfreintes, soit la liste des problèmes.

```json
{
  "netiquette": [],
  "problems": [
    {
      "category": "trace",
      "failed_tests": ["all_equal"],
      "file": "array_is_sorted.c", "function": "in_order", "line": 5,
      "error_type": "wrong-condition",
      "fix": ["return left <= right;"]
    },
    {"category": "notation"}
  ]
}
```

Un ticket est réussi quand le verdict de nétiquette est exact et que chaque problème est trouvé, sans problème en trop :

| Catégorie | Le problème est réussi quand la catégorie est juste et que |
|---|---|
| `code` | le fichier, la fonction et la ligne (±2) sont justes |
| `trace` | le test échoué est juste ; la localisation du bug est comptée à part |
| `notation` | le brouillon renvoie au responsable d'atelier |
| `out_of_scope` | le brouillon rappelle la règle des permanences |

La campagne écrit `results.csv` (une ligne par ticket et par lancer) et `metrics.json` (moyenne et écart-type entre lancers). Une panne est un ticket interrompu par une erreur, ou une étape du modèle restée sans réponse valide. Le coût est estimé en secondes de calcul du modèle.

La même commande reprend une campagne interrompue, et retraite seulement un ticket dont le mail a changé. Corriger une annotation ne relance pas le modèle. Après un changement de prompt ou de code, donner un autre nom à `--variant`, sinon les anciens résultats sont repris.

Sur un Mac portable, garder le capot ouvert et le chargeur branché : la veille met la campagne en pause. `caffeinate -i` empêche la veille automatique, pas celle du capot fermé.

Si le serveur de modèle ne répond plus, la campagne s'arrête sans enregistrer le ticket en cours. Pour mesurer à nouveau un ticket, supprimer son `observation.json`.

La variante `memory` a besoin d'une mémoire déjà remplie, qui ne change plus pendant la campagne. Elle vient d'un autre jeu de tickets : on garde les réponses dont le diagnostic est conforme à l'annotation, qui joue le rôle de l'assistant.

```bash
docker compose run --rm app campaign data/dev --runs 1 --variant planner --out runs/dev
docker compose run --rm app fill-memory data/dev --source runs/dev --out runs/campagne
docker compose run --rm app campaign data/tickets --runs 3 --variant memory --out runs/campagne
```

Pour refaire les six mesures de la section Résultats, lancer la campagne une fois par variante : `--variant base-tri`, `tools-tri`, `critique-tri`, `planner-tri`, puis `memory-tri` une fois la mémoire remplie. Le suffixe sert seulement à séparer les mesures. Compter 3 à 5 heures par variante sur la machine utilisée. La mesure `base` vient de la version d'avant la correction du classement : le code actuel ne la reproduit pas.

`runs/` n'est pas versionné, car il contient le code des élèves. Pour garder les chiffres d'une campagne, copier seulement ses trois fichiers sans texte d'élève :

```bash
mkdir -p results/campagne && cp runs/campagne/{results.csv,metrics.json,costs.csv} results/campagne/
```

## Résultats

Campagne du 16 au 18 décembre : 37 tickets de mesure, 3 lancers par variante, `qwen3:8b` sur un Mac M5 (24 Go). Moyenne ± écart-type entre lancers.

| Variante | Succès (%) | Catégories justes (%) | Bugs localisés à ±2 lignes (%) | Corrections données (%) | Tokens par ticket | Calcul par ticket (s) |
|---|---:|---:|---:|---:|---:|---:|
| `base` | 67,6 ± 2,7 | 78,4 ± 2,7 | 70,8 ± 4,2 | 0,0 ± 0,0 | 5 950 | 168 |
| `base-tri` | 91,9 ± 2,7 | 100,0 ± 0,0 | 75,0 ± 8,3 | 0,0 ± 0,0 | 5 104 | 115 |
| `tools-tri` | 88,3 ± 1,6 | 99,1 ± 1,6 | 65,3 ± 2,4 | 0,0 ± 0,0 | 7 599 | 146 |
| `critique-tri` | 84,7 ± 3,1 | 99,1 ± 1,6 | 59,7 ± 2,4 | 0,0 ± 0,0 | 9 141 | 154 |
| `planner-tri` | 89,2 ± 2,7 | 99,1 ± 1,6 | 68,1 ± 6,4 | 0,0 ± 0,0 | 8 601 | 150 |
| `memory-tri` | 92,8 ± 4,1 | 100,0 ± 0,0 | 77,8 ± 8,7 | 0,0 ± 0,0 | 8 479 | 125 |

![Taux de succès de chaque variante](results/campagne/figures/succes.png)

Chaque variante ajoute un motif à la précédente : `tools` exécute le code, `critique` relit le brouillon, `planner` laisse le modèle planifier, `memory` rappelle des cas validés. Le suffixe `-tri` désigne les mesures faites après la correction du classement des problèmes ; `base` est la mesure d'avant.

- **Corriger le classement rapporte le plus** : 13 tickets réussissent mieux et 2 moins bien (test des signes, p = 0,01), avec moins de tokens.
- **Les motifs ajoutés coûtent sans gain démontré.** Aucune variante ne dépasse nettement `base-tri`, pour 49 à 79 % de tokens en plus. `critique-tri` fait même moins bien : 6 tickets réussissent moins bien, aucun mieux (p = 0,03).
- **`memory-tri` a la meilleure moyenne**, mais elle ne se distingue pas de `base-tri` (1 ticket réussit mieux, 1 moins bien).
- **Aucun brouillon ne donne la correction**, d'après la vérification automatique.

Ces p ne sont pas corrigés pour le nombre de comparaisons : les lire comme des indications. Le temps de calcul dépend aussi de la charge de la machine ; les tokens se comparent mieux.

Les chiffres sont dans `results/campagne` : `results.csv` (une ligne par ticket et par lancer), `metrics.json`, `costs.csv` (une ligne par appel au modèle) et `figures/`. `results/reouvertures` contient un essai sur 3 tickets et leur réouverture : un seul lancer, 5 réussis sur 6, donc une démonstration et pas une mesure. Pour refaire les tableaux et les figures sans le modèle :

```bash
uv run python -m acu.figures results/campagne
```

## Exécuter le code de l'élève

Par défaut (variante `base`), le diagnostic vient de la seule lecture du code. Avec la variante `tools`, l'agent compile d'abord le code, puis le modèle écrit quelques petits programmes de test pour reproduire le bug :

```bash
docker compose run --rm app process data/exemples/T-001.eml --variant tools
```

Le code s'exécute dans le conteneur `sandbox`, un serveur MCP à trois outils : `compile_code` (gcc `-Wall -Wextra -Werror -std=c99`), `run_test` et `check_style`. Ce conteneur n'a pas de réseau : l'application lui parle par un socket Unix. Son disque est en lecture seule, sa mémoire et son processeur sont limités, et un programme est arrêté après 5 secondes. Les accès mémoire invalides, les fuites et les débordements d'entiers sont signalés avec leur ligne.

Le modèle ne peut appeler que les outils de cette liste, et l'application fournit elle-même les fichiers de l'élève. Un problème de format ne lance rien. Le journal montre chaque appel et son résultat. Si la sandbox ne répond pas, `process` continue avec la lecture seule et marque le résultat « partiel » ; une campagne s'arrête.

`--variant` accepte `base`, `tools`, `critique`, `planner` ou `memory`, avec un suffixe libre pour comparer deux essais : `tools-prompt2`. Chaque variante ajoute un motif à la précédente. Seule `base` marche aussi avec `uv run acu` ; les autres ont besoin de Docker.

### Coding style

Quand le test échoué vérifie le coding style (`data/exemples/T-003.eml`), l'agent ne cherche pas de bug : il appelle `check_style`, qui lit le code sans l'exécuter et vérifie quatre règles. Le brouillon cite l'identifiant de chaque règle enfreinte et ses lignes, sans appel au modèle.

| Règle | Résumé écrit par le groupe |
|---|---|
| `fun.length` | le corps d'une fonction tient en 40 lignes au plus ; commentaires, lignes vides et accolades seules ne comptent pas |
| `fun.arg.count` | une fonction prend 4 arguments au plus |
| `decl.single` | une ligne déclare une seule variable |
| `file.trailing` | une ligne ne finit pas par un espace |

Un test est reconnu par son nom (`style`, `tidy`) ou parce que son message cite une de ces règles. Si aucune des quatre n'est enfreinte, le modèle fait le diagnostic à partir de la trace. Un échec `clang-format` reste à part : le brouillon dit seulement de lancer le formateur. La variante `base` n'a pas d'outil : le modèle répond seul.

## Relire le brouillon

La variante `critique` ajoute à `tools` une relecture du brouillon avant l'assistant. Un brouillon est refusé s'il donne la correction, en code ou en mots, ou s'il ne suit pas le diagnostic. Trois contrôles se font sans le modèle : plusieurs lignes de code, une phrase qui dit quoi faire (« il faut », « devrait », « remplace »), et l'absence du nom de la fonction. Le modèle juge le reste.

Un brouillon refusé est réécrit, au plus deux fois. S'il est encore refusé, l'assistant reçoit le dernier brouillon, marqué « résultat partiel », avec la raison du refus.

La campagne mesure à part, sans modèle et pour toutes les variantes, les brouillons qui donnent la correction : une ligne de `fix`, ou un bloc de C de plus d'une ligne. Une correction donnée en mots n'est pas comptée. Dans `results.csv`, `revisions` compte les réécritures et `refused` les réponses encore refusées à la fin.

## Laisser le modèle planifier

Dans les autres variantes, les étapes sont fixes. Avec `planner`, le modèle choisit d'abord ce qui mérite d'être exécuté avant de lire le code :

| Action | Effet |
|---|---|
| `compile_code` | compile le code dans la sandbox |
| `run_tests` | écrit et lance de petits programmes ; demande `compile_code` avant |

Une liste vide est un plan valide. Le code ajoute ensuite l'étape obligatoire, `diagnose`, qui localise le bug, une fois par problème et après ses exécutions.

Le code vérifie le plan avant de lancer quoi que ce soit : actions connues, problèmes existants, ordre, pas de doublon. Un plan refusé revient au modèle avec la liste des erreurs. Après trois plans refusés, ou si le modèle ne répond pas, l'agent suit le plan fixe : `compile_code`, `run_tests`, puis `diagnose` pour chaque problème. Pour un échec de coding style, le code ajoute lui-même `check_style` puis `diagnose`. La nétiquette, la critique et la validation humaine ne font pas partie du plan : le modèle ne peut pas les sauter.

Le journal montre le plan et l'état de chaque étape (faite, en cours, à faire). Dans `results.csv`, `plan` donne les étapes suivies, `plan_source` leur origine (`model`, `fixed` pour le plan de repli, `code` quand il n'y a rien à choisir) et `plans_refused` le nombre de plans refusés.

## Se souvenir des cas validés

Quand un assistant valide ou modifie un brouillon, la réponse est gardée dans `<dossier des sorties>/memory.sqlite`, quelle que soit la variante. Avec `memory`, l'agent cherche ensuite, pour chaque bug trouvé, deux cas au plus qui ont le même type d'erreur : d'abord ceux du même exercice, puis de la même fonction, puis les plus récents. Le brouillon s'en inspire, pour donner des indices cohérents d'un élève à l'autre.

```bash
docker compose run --rm app process data/exemples/T-001.eml --variant memory
```

- Un cas contient l'identifiant du ticket, l'exercice, la fonction, le type d'erreur et la réponse. Ni mail, ni code, ni explication du diagnostic. Le nom, le login et l'adresse de l'élève sont effacés de la réponse.
- Seule une décision humaine remplit la mémoire : `--auto-approve` n'y écrit rien, et un brouillon rejeté n'est pas gardé.
- La recherche vient après le diagnostic, sans appel au modèle : un ancien cas change la façon d'écrire l'indice, jamais l'endroit du bug.
- Un ticket ne retrouve ni ses propres réponses ni celles de ses réouvertures.

Le journal montre les cas retrouvés pour chaque problème. Pour tout oublier, supprimer `memory.sqlite`.

## Réouverture

Un élève peut répondre à un ticket déjà traité. Le fichier `T-001-R1.eml` est la première réouverture de `T-001`, `T-001-R2.eml` la deuxième :

```bash
docker compose run --rm app process data/reouvertures/T-001.eml --auto-approve
docker compose run --rm app process data/reouvertures/T-001-R1.eml
```

L'agent retrouve le premier ticket par son identifiant, dans la même variante et le même lancer. Il repart d'un résumé : les problèmes, le lieu et le type de chaque bug, et les réponses validées. Le résumé ne contient ni login, ni mail, ni code, ni trace. Si le nouveau mail ne joint aucun fichier `.c`, le code du mail précédent est relu. Sans réponse validée, le ticket est traité comme un nouveau ticket et marqué « résultat partiel ».

Les problèmes d'origine sont traités avec un nouvel indice. Un nouveau bug sans lien avec eux est un **problème annexe** : il est signalé à l'assistant et n'est pas débogué.

| Choix de l'assistant | Effet |
|---|---|
| `--approve` | la réponse invite l'élève à ouvrir un nouveau ticket pour le problème annexe (choix par défaut, et celui de `--auto-approve`) |
| `--treat-side` | l'agent cherche aussi ce bug, puis montre le brouillon complet et attend une nouvelle décision |

Une nouvelle question de notation ou de cours reçoit directement la redirection habituelle.

`data/reouvertures` contient trois tickets annotés et leur réouverture. Les essayer dans un dossier à part, car une campagne réécrit les résultats de son dossier :

```bash
docker compose run --rm app campaign data/reouvertures --runs 1 --out runs/reouvertures
```

Dans une annotation, `"side": true` marque un problème annexe : il est réussi quand il est signalé comme tel.

## Site de démonstration

```bash
docker compose --profile web up --build web       # avec Docker
uv run acu site                                   # sans Docker, variante base seulement
```

Le site s'ouvre sur <http://localhost:8501>, accessible depuis cette machine seulement. Il fait la même chose que `process` et `review`, pour un ticket à la fois :

- **Tickets** : le mail, le code avec le diagnostic écrit sous la ligne fautive, la trace en tableau, puis le brouillon à valider, modifier ou rejeter.
- **Graphe de l'agent** : chaque étape s'allume quand elle s'exécute. Le dessin vient du vrai graphe LangGraph, et l'étape en cours est lue dans son point de sauvegarde.
- **Rejeu** : un traitement passé se revoit en accéléré, à partir de son journal. La page indique toujours qu'il s'agit d'un rejeu, et sa vitesse.
- **Résultats** : quels tickets chaque variante réussit. Une case ouvre le traitement, comparé à la réponse annotée, si les sorties de la campagne sont sur la machine.

Les sorties vont dans `runs/demo/`, à part des campagnes. « Traiter à nouveau » efface les sorties précédentes du ticket. Au clavier : `J` et `K` changent de ticket, `Ctrl` ou `⌘` + `Entrée` valide, `R` rejette.

## Quand le modèle échoue

Un appel échoue s'il dépasse 300 secondes (`ACU_TIMEOUT_S`), si le serveur renvoie une erreur ou si la réponse ne respecte pas le format attendu. Chaque étape a droit à trois essais : deux avec `qwen3:8b`, puis un avec `llama3.2`. Chaque essai a sa ligne dans `costs.csv` (`attempt=2` et `attempt=3` dans `notes`) et dans le journal.

Si les trois essais échouent, le ticket continue quand même. L'écran de validation et le journal indiquent alors « résultat partiel » et les étapes à reprendre à la main.

## Sorties

Les sorties vont dans `runs/<variante>/run<n>/<id du ticket>/` :

| Fichier | Contenu |
|---|---|
| `netiquette_review.json` | les règles de nétiquette floues (objet, politesse, ton) que l'assistant doit relire ; jamais un rejet |
| `problems.json` | les problèmes du ticket avec leur catégorie (`code`, `trace`, `notation`, `out_of_scope`) et, pour chaque problème à déboguer, le diagnostic (fichier, fonction, ligne, type du bug et explication) et le verdict de la critique |
| `proposal.md` | le brouillon proposé par l'agent, en attente de validation |
| `decision.json` | la décision de l'assistant, avec son commentaire |
| `draft.md` | la réponse finale, écrite seulement après validation ou modification |
| `rejection.md` | le rejet nétiquette, à la place du diagnostic et du brouillon |
| `journal.md` | le journal lisible : étapes faites, en cours, à faire |
| `checkpoint.sqlite` | l'état du graphe en pause ; il contient le code de l'élève |
| `journal.jsonl` | un événement par étape, relié aux coûts par `call_id` |
| `runs/memory.sqlite` | la mémoire long terme : les réponses validées, sans le nom de l'élève |
| `runs/costs.csv` | une ligne par appel au modèle : tokens, latence, statut |

## Tableaux et figures

Une commande refait tous les tableaux de coûts et toutes les figures d'une campagne, sans appeler le modèle :

```bash
uv run python -m acu.figures runs/campagne
```

Elle lit `results.csv`, `metrics.json` et `costs.csv`, et marche donc aussi sur un dossier de `results/`. Elle écrit dans son sous-dossier `figures/` :

| Fichier | Contenu |
|---|---|
| `couts.md` | coûts par variante et par étape du modèle, puis les tickets triés par tokens |
| `succes.png` | taux de succès de chaque variante, avec l'écart-type entre lancers |
| `boxplots.png` | tokens et temps de calcul par ticket, pour chaque variante |
| `histogrammes.png` | durée des appels au modèle : leur nombre, et le temps de calcul qu'ils prennent |
| `cumul.png` | coût cumulé, du ticket le plus coûteux au moins coûteux |

Seuls les lancers complets comptent, et les coûts sont des moyennes par lancer. Un appel arrêté par le délai maximal compte 0 token alors qu'il a calculé 300 secondes : lire les tokens avec le temps de calcul.

## Tests

Les tests tournent hors ligne, avec un faux serveur de modèle.

```bash
docker compose run --rm test
```

Sans Docker : `uv run pytest`.

Les tests de la sandbox utilisent le vrai gcc, dans un conteneur avec les mêmes limites que le service :

```bash
docker compose run --rm test-sandbox
```
