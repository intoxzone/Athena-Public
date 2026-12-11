# Athena

Assistant vocal **local** pour Windows, en français. Athena écoute (ou lit ce que tu tapes), réfléchit avec un modèle de langage qui tourne **sur ton PC** via [Ollama](https://ollama.com), puis répond à l'écran et à voix haute.

Le but : un assistant utile au quotidien qui garde tes données chez toi. Le modèle, la reconnaissance vocale et la synthèse vocale sont tous locaux ; seules les recherches web, la météo et les services que tu actives (mails, agenda) sortent de ta machine.

> Projet personnel, en développement actif. Il est utilisé tous les jours par son auteur, mais n'a été testé que sur une seule configuration (voir « Matériel »). Attends-toi à devoir adapter quelques réglages.

## Aperçu

Une interface sombre et sobre : l'historique des discussions à gauche, la conversation au centre, les compteurs et le menu des rappels en haut.

**Recherche web et sources.** Une question d'actualité lance une recherche ; les sources s'affichent sous la réponse avec le moteur qui les a trouvées, et un bouton « Lire » résume la page. Le compteur « Brave », en haut, suit le quota de recherches du mois.

![Une réponse avec ses sources](docs/captures/Athena-1.png)

**Rappels.** Le menu « Rappels », à gauche de « News IA », liste les rappels, minuteurs et réveils en cours. On peut les modifier (texte, date, heure) ou les supprimer, à la souris comme à la voix.

![Le menu des rappels](docs/captures/Athena-3.png)

**Réglages.** Le choix du micro et de la sortie audio, et l'affichage des compteurs. Le reste se règle dans `config.toml`.

![Le panneau des réglages](docs/captures/Athena-2.png)

## Ce qu'Athena sait faire

- **Deux modes** : écrit (clavier, par défaut) et oral (micro). Le micro-interrupteur bascule de l'un à l'autre ; la voix n'est chargée qu'à la première activation du micro.
- **Réveil par la voix** : dis « Athena », puis ta question. Commandes « stop », « mets-toi en veille », « déconnecte ».
- **Recherche web** avec sources cliquables sous la réponse (via ta propre instance [SearXNG](https://docs.searxng.org)). Chaque source indique le moteur qui l'a trouvée (« via Google », « via Bing »). Le compteur « Brave », en haut, affiche les requêtes du mois (« 40 / 1000 ») : il passe à l'orange vers 900 et, vers 995 (réglable), Athena cesse d'interroger Brave pour ne pas dépasser le quota gratuit. Avec une clé d'administration Brave, le chiffre vient de Brave lui-même et compte aussi les autres usages de ta clé. Une recherche de secours, **[Tavily](https://tavily.com)** (facultative, quota gratuit), prend le relais quand Brave est en pause ou que SearXNG est en panne.
- **Lecture d'une page web** : colle un lien ou clique sur « Lire » sous une source, Athena résume la page.
- **Lecture automatique des sources** : après une recherche, « résume tout » ou « lis les 2 premiers articles » lit les premières sources et en fait un court résumé, avec le numéro de chaque source.
- **Documents joints** : PDF, Word (`.docx`), Excel (`.xlsx`), PowerPoint (`.pptx`), OpenDocument (`.odt`) et fichiers texte (`.txt`, `.md`, `.csv`…). **Glisse le fichier dans la fenêtre**, clique sur le trombone, ou colle-le (Ctrl+V d'un fichier copié, ou son chemin), puis demande un résumé ou pose une question : « résume le document », « résume la page 3 », « quel est le budget ? ». Athena ne donne au modèle que les passages utiles, cite la page ou la partie, et le contenu reste sur ton PC. Les PDF scannés (images) ne sont pas lus.
- **Exposés et biographies d'après Wikipédia** : « fais-moi un exposé sur Charlemagne », « qui est Marie Curie ? », « parle-moi de la photosynthèse ». Athena lit l'article et rédige **uniquement d'après ce texte** au lieu de répondre de mémoire (un petit modèle invente facilement sur les sujets de connaissance). « Développe » ou « en 50 lignes » juste après reprend le même article.
- **Mention « réponse de mémoire, non vérifiée »** sous les réponses de connaissance faites sans recherche, pour savoir quand se méfier.
- **Minuteurs, rappels et réveils** : « minuteur de 10 minutes », « rappelle-moi dans une heure d'appeler Paul », « rappelle-moi dans 2 jours de… », « rappelle-moi demain à 9 h de… », « réveille-moi à 7 h 30 », « quels sont mes rappels ? », « annule le minuteur », « supprime le premier rappel ». Le menu « Rappels » permet aussi de les modifier ou de les supprimer. Tout est local ; quand un rappel sonne : carillon doux, message à l'écran, fenêtre passée devant et voix si le micro est allumé (Athena doit être ouverte).
- **Météo à la demande** : « quel temps demain à Lyon ? », « va-t-il pleuvoir ce week-end ? », « faut-il un parapluie ce soir ? » (Open-Meteo). C'est le code qui écrit la réponse, sans modèle donc sans invention.
- **Calculs, conversions et devises exacts** : « combien font 17 % de 240 ? », « 5 miles en km », « 80 dollars en euros » (taux de la Banque centrale européenne), TVA et réductions. Fait par le code : un petit modèle calcule mal.
- **Mails (lecture seule)** : « résume mes mails ». Le résumé n'est jamais lu à voix haute, seul le nombre de mails non lus l'est.
- **Agenda Google (lecture seule)** : « j'ai quoi de prévu demain ? ».
- **Offres d'emploi** : « cherche des offres de cariste » (recherche web, ou API France Travail si tu y as accès).
- **Routine du matin** : météo ([Open-Meteo](https://open-meteo.com)), agenda, mails, offres d'emploi et actualités, enchaînés en un seul message.
- **News IA** : repère les nouveaux modèles de langage qui tiennent sur ta carte graphique et des articles en français.
- **Historique des discussions** dans une barre latérale (3 jours de conservation, discussions épinglables).

Les outils (mails, agenda, emploi, pages web, documents, routine) sont déclenchés **par le code**, pas par le modèle : un petit modèle local appelle mal les outils, et ça évite qu'un texte piégé dans un mail ou une page lui donne des ordres.

## Ce qui tourne en local

| Rôle | Composant |
|---|---|
| Modèle de langage | [Ollama](https://ollama.com) (`qwen3.5:9b` par défaut) |
| Transcription de la voix | [whisper.cpp](https://github.com/ggml-org/whisper.cpp) (`whisper-server`, sur le processeur) |
| Mot de réveil | [Vosk](https://alphacephei.com/vosk/) (modèle français léger) |
| Détection de fin de phrase | [Silero VAD](https://github.com/snakers4/silero-vad) |
| Synthèse vocale | [Kokoro-ONNX](https://github.com/thewh1teagle/kokoro-onnx) (voix française `ff_siwis`) |
| Interface | [PySide6](https://doc.qt.io/qtforpython-6/) (Qt) |

## Matériel et système

- **Windows 10/11 uniquement** (registre Windows, lanceurs `.bat`, démarrage d'Ollama).
- **Python 3.12** (le fichier de configuration utilise `tomllib`).
- Testé sur : Ryzen 7 5700X, 32 Go de RAM, AMD Radeon RX 6650 XT **8 Go**. Le modèle de 9 milliards de paramètres occupe environ 6,4 Go de VRAM : sur une carte de 8 Go, c'est la ressource critique. Whisper tourne donc volontairement sur le processeur pour laisser toute la VRAM au modèle.
- Avec une autre carte, change `modele` et `taille_contexte` dans la section `[llm]` de la configuration.

## Installation

Deux façons de faire : **l'installateur** (recommandé, un double-clic) ou **l'installation à la main**. Dans les deux cas, Athena attend la même arborescence : le code dans un dossier, et ses modèles dans des dossiers voisins.

```
Athena/               ← dossier racine, nom libre
├─ app/               ← ce dépôt (le nom du dossier est libre aussi)
├─ venv/              ← environnement Python
├─ whisper/           ← ggml-small-q5_1.bin (modèle Whisper)
├─ whisper-cpu/       ← build processeur de whisper.cpp, avec whisper-server.exe
├─ kokoro/            ← kokoro-v1.0.onnx et voices-v1.0.bin
├─ vosk/              ← vosk-model-small-fr-0.22/
└─ silero/            ← silero_vad.onnx
```

### Installation automatique (recommandée)

**1. Installe les deux programmes que le script ne peut pas installer à ta place :**
- **Python 3.12** depuis [python.org](https://www.python.org/downloads/) (ou `winget install Python.Python.3.12`). Une autre version (3.13…) ne convient pas : le script cherche précisément la 3.12.
- **Ollama** depuis [ollama.com](https://ollama.com) (ou `winget install Ollama.Ollama`).

**2. Mets le code dans un dossier**, lui-même rangé dans un dossier racine vide de ton choix (par exemple `D:\Athena\app`). Tu peux utiliser `git clone`, ou le bouton « Code › Download ZIP » de GitHub puis dézipper.

**3. Double-clique sur `Installer.bat`**, dans le dossier du code. Il crée les dossiers voisins, puis installe :
- Whisper : les programmes (version processeur) et le modèle `small` (~190 Mo) ;
- Kokoro (~340 Mo), Vosk (~40 Mo) et Silero VAD (~2 Mo) ;
- l'environnement Python `venv/` et les dépendances de `requirements.txt` ;
- `config.toml`, copié depuis `config.exemple.toml` ;
- le modèle Ollama `qwen3.5:9b` (~6,6 Go).

Compte un peu plus de 7 Go de téléchargement en tout : de quelques minutes à une heure, selon ta connexion. Le script peut être **relancé sans risque** : ce qui est déjà installé est sauté, et un `config.toml` existant n'est jamais écrasé. Si le réseau coupe, relance-le. À la fin, un bilan indique ce qui est en place ou manquant.

Options, à écrire après le nom du script dans un terminal (par exemple `.\Installer.bat -SansOllama`) :

| Option | Effet |
|---|---|
| `-SansOllama` | ne télécharge pas le modèle de langage |
| `-SansPython` | ne crée pas le `venv` et n'installe pas les dépendances |
| `-Forcer` | retélécharge tout, même ce qui est déjà présent (sauf `config.toml`) |
| `-ModeleOllama "nom:taille"` | autre modèle Ollama que `qwen3.5:9b` |
| `-VersionWhisper "v1.9.2"` | autre version de whisper.cpp |

Les versions des composants sont **volontairement figées** sur celles qui ont été testées : whisper.cpp **v1.9.2** (les versions 1.9.3 et suivantes ne publient plus de binaires Windows) et Silero VAD **v6.2.3**. Le détail est dans `installer.ps1`.

Passe ensuite à la [configuration](#configuration).

### Installation à la main

**1. Crée l'arborescence** indiquée plus haut.

**2. Récupère les modèles :**

- **Ollama** : installe-le depuis [ollama.com](https://ollama.com), puis `ollama pull qwen3.5:9b`.
- **Whisper** : binaires Windows `whisper-bin-x64.zip` de la version [v1.9.2](https://github.com/ggml-org/whisper.cpp/releases/tag/v1.9.2) de whisper.cpp (les versions 1.9.3 et suivantes n'en fournissent plus), à dézipper de façon que `whisper-server.exe` se trouve directement dans `whisper-cpu/` (le zip contient un dossier `Release` : copie son contenu, pas le dossier lui-même) ; modèle `ggml-small-q5_1.bin` sur [Hugging Face](https://huggingface.co/ggerganov/whisper.cpp), à mettre dans `whisper/`.
- **Kokoro** : `kokoro-v1.0.onnx` et `voices-v1.0.bin` dans les versions du dépôt [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx).
- **Vosk** : `vosk-model-small-fr-0.22` sur la [page des modèles Vosk](https://alphacephei.com/vosk/models).
- **Silero VAD** : `silero_vad.onnx` de la version [v6.2.3](https://github.com/snakers4/silero-vad/tree/v6.2.3/src/silero_vad/data) du dépôt silero-vad (la branche principale contient un modèle plus récent, non testé).

**3. Python.** Dans PowerShell, depuis le dossier racine :

```powershell
py -3.12 -m venv venv
.\venv\Scripts\python.exe -m pip install -r app\requirements.txt
```

### Configuration

Si tu as utilisé l'installateur, `config.toml` existe déjà. Sinon, copie le modèle :

```powershell
cd app
copy config.exemple.toml config.toml
```

Ouvre `config.toml` : le fichier est commenté ligne par ligne. Tout réglage absent garde sa valeur par défaut, et une erreur de saisie n'empêche jamais Athena de démarrer (un message `[Config]` s'affiche).

À régler en priorité :
- ta recherche web : `[recherche] url` (adresse de ton SearXNG) et `utilisateur` ; tant qu'ils ne sont pas remplis, la recherche web est désactivée et Athena le dit ;
- ta ville et tes coordonnées : `[emploi]` et `[routine]` (Paris par défaut) ;
- ton prénom pour la salutation vocale : `[ecoute] prenom` (facultatif) ;
- le nom de ton micro dans les profils `[profils.N]`, pour ajuster le volume (facultatif).

Les chemins des modèles et d'Ollama ont des valeurs par défaut : ne les change que si tes dossiers sont ailleurs.

### Lancer

- **Avec la console** (pour voir les messages) : double-clic sur `Athena-console.bat`.
- **Sans console** : lance `Athena.pyw` avec le `pythonw.exe` du venv ; les messages vont dans `athena.log`. Tu peux en faire un raccourci ; une icône ronde est fournie dans `assets/athena-qt.ico`.

Si Ollama ne tourne pas, Athena lance son serveur toute seule (`ollama serve`, sans fenêtre). À la fermeture, elle décharge le modèle de la mémoire vidéo.

## Secrets

**Aucun mot de passe n'est écrit dans un fichier.** Ils se déclarent comme variables d'environnement Windows, une seule fois :

```powershell
setx ATHENA_SEARX_PASSWORD "ton-mot-de-passe"
```

puis ferme et rouvre ton terminal. Variables utilisées :

| Variable | Pour quoi |
|---|---|
| `ATHENA_SEARX_PASSWORD` (et `ATHENA_SEARX_USER`, ou `[recherche] utilisateur`) | recherche web (authentification basique de ton SearXNG) |
| `ATHENA_MAIL_1_PASSWORD`, `ATHENA_MAIL_2_PASSWORD`… | une variable par boîte mail déclarée dans `config.toml` |
| `ATHENA_GOOGLE_CLIENT_ID`, `ATHENA_GOOGLE_CLIENT_SECRET` | agenda Google (puis `Connecter-agenda.bat`, une seule fois) |
| `ATHENA_FT_ID`, `ATHENA_FT_SECRET` | API France Travail (facultatif) |
| `ATHENA_BRAVE_ADMIN_KEY` | compteur officiel Brave : clé d'administration avec le seul droit `usage:read` (facultatif) |
| `ATHENA_TAVILY_KEY` | recherche de secours Tavily (facultatif) |

Gmail demande un « mot de passe d'application » ; Proton passe par Proton Mail Bridge. Les détails sont dans `config.exemple.toml`.

### Agenda Google (facultatif)

Athena lit tes agendas avec le seul droit `calendar.readonly`. Il faut ta propre application Google :

1. Dans la [console Google Cloud](https://console.cloud.google.com), crée un projet et active l'API **Google Calendar**.
2. Crée un identifiant OAuth de type **application de bureau** et note son identifiant client et son secret.
3. Définis `ATHENA_GOOGLE_CLIENT_ID` et `ATHENA_GOOGLE_CLIENT_SECRET` (commande `setx`, voir plus haut), puis rouvre ton terminal.
4. Lance `Connecter-agenda.bat` une seule fois : ton navigateur s'ouvre, tu acceptes l'accès en lecture.
5. Pour que l'autorisation n'expire pas au bout de 7 jours, passe l'application de « Test » à « En production » dans l'écran de consentement OAuth.

L'autorisation est gardée dans `agenda_token.json`, un fichier **secret** que Git ignore.

## Confidentialité

- Le modèle, la voix et la transcription tournent sur ton PC.
- **Mails et agenda** : accès en lecture seule (Athena ne peut ni envoyer, ni supprimer, ni marquer « lu »). Leur contenu n'est jamais écrit dans les logs et, par défaut, pas non plus dans l'historique des discussions. Le réglage `[historique] garder_prive = true` les y enregistre en entier (en texte clair, 3 jours) pour rouvrir une discussion avec la même mise en page ; passer à `false` efface ce qui avait été gardé. Dans tous les cas, ils ne sont jamais redonnés au modèle. L'agenda est fabriqué par le code sans passer par le modèle.
- **Documents joints** : leur contenu ne va qu'au modèle local, jamais à un service sur Internet. Le nom du fichier et son contenu ne sont pas écrits dans les logs.
- **Sorties vers Internet** : ton instance SearXNG, l'API Brave (compteur officiel) et Tavily si tu les actives, Open-Meteo (seules les coordonnées de la météo sont envoyées), les taux de change de la Banque centrale européenne (Frankfurter), le serveur IMAP de tes boîtes, Google Calendar si tu l'actives, et les listes publiques de modèles et d'articles pour « News IA ».
- Les fichiers personnels (`config.toml`, `history.json`, `prefs.json`, `agenda_token.json`, `athena.log`) sont ignorés par Git. Ne les publie jamais.

## Limites connues

- **La recherche web demande ta propre instance SearXNG** (format JSON activé) avec authentification basique : le code attend actuellement un mot de passe. Sans elle, Athena répond sans chercher.
- Un modèle de 9 milliards de paramètres reste faillible : il peut se tromper ou inventer. Une consigne d'honnêteté, les sources affichées, les exposés rédigés d'après Wikipédia et la mention « réponse de mémoire, non vérifiée » limitent le problème sans le supprimer.
- Le mot « stop » n'est pas entendu pendant qu'Athena parle dans des haut-parleurs (sa propre voix le couvre) ; il l'est entre deux phrases, et le bouton Stop marche toujours.
- L'API France Travail est désactivée par défaut (`source = "web"`) : elle a été écrite d'après la documentation, sans pouvoir être validée avec de vraies clés.
- Whisper `small` se trompe parfois sur les noms propres et sur certains mots (« rappel » devient « appel ») ; l'option `amorce` de la configuration aide à l'orienter, et le code rattrape les erreurs les plus courantes pour les minuteurs et les rappels.
- Documents : les PDF scannés ne sont pas lus (pas de reconnaissance de texte) ; les images, graphiques, commentaires et formules Excel sont ignorés. Un résumé de gros document peut durer plusieurs minutes (le bouton Stop l'interrompt).

## Structure du code

| Fichier | Rôle |
|---|---|
| `ui_qt.py`, `qtkit.py` | interface PySide6 (fenêtre, widgets maison) |
| `engine.py` | moteur : écoute, transcription, modèle, voix, outils |
| `agenda.py`, `connecter_agenda.py` | Google Agenda (OAuth, lecture seule) |
| `veille.py` | « News IA » |
| `history.py` | historique des discussions |
| `reminders.py` | minuteurs, rappels et réveils |
| `documents.py` | lecture des documents joints (PDF, Word, Excel, PowerPoint, OpenDocument, texte) |
| `tavily.py` | recherche de secours Tavily |
| `usage.py` | compteur mensuel des recherches Brave |
| `meteo.py` | météo à la demande (Open-Meteo) |
| `calcul.py` | calculs, conversions d'unités et de devises |
| `logs.py` | horodatage de la console |
| `Installer.bat`, `installer.ps1` | installateur : modèles, programmes, environnement Python, modèle Ollama |
| `Athena.pyw`, `Athena-console.bat` | lanceurs sans et avec console |
| `assets/` | icônes de la fenêtre et police d'icônes |

## Licence

[MIT](LICENSE).
