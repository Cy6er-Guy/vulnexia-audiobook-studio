# VULNEXIA Audiobook Studio

**Anticiper. Détecter. Protéger. — VULNEXIA**  
Studio indépendant pour créer des livres audio illustrés en vidéo YouTube. GPL-3.0, auto-hébergé, sans GPU et sans API payante obligatoire.

## Démarrage

La branche `main` conserve la version stable du Studio ; pour utiliser la chaîne autonome et Postiz intégrés décrits plus bas, choisir explicitement la branche `develop` (`git clone --branch develop https://github.com/Cy6er-Guy/vulnexia-audiobook-studio.git` pour une nouvelle installation de cette variante).

Prérequis : Linux amd64 recommandé, Docker Engine avec Compose v2, connexion Internet au premier build et téléchargement des modèles. Aucun périphérique GPU ni CUDA.

```bash
git clone https://github.com/Cy6er-Guy/vulnexia-audiobook-studio.git
cd vulnexia-audiobook-studio
cp .env.example .env
bash start.sh up
docker compose logs -f worker
```

**Avant de démarrer**, éditer .env : le port est désormais publié sur **0.0.0.0:8080** et le serveur refuse les requêtes sans mot de passe si le bind est public. Définir STUDIO_PASSWORD à une valeur forte et unique (STUDIO_USER=admin par défaut), puis accéder via un reverse proxy HTTPS et restreindre le pare-feu OVH. Basic Auth ne chiffre pas le trafic : ne pas transmettre les identifiants en HTTP sur Internet. Pour un tunnel SSH, définir BIND_IP=127.0.0.1 et utiliser `ssh -L 8080:127.0.0.1:8080 utilisateur@serveur`. ALLOW_INSECURE_NO_AUTH=1 est uniquement une dérogation explicite pour un réseau de test isolé. Le studio est mono-utilisateur, pas un SaaS multi-tenant. Ne pas exposer Valkey, les volumes, ni Ollama sur Internet.

## Flux de travail

1. Créer un projet, coller un texte ou importer un TXT UTF-8 / EPUB sans DRM. L'ordre de lecture EPUB suit le spine.
2. Analyser : les règles découpent les paragraphes, phrases et dialogues en blocs de 40–90 mots (environ 15–45 secondes à un débit moyen ; les paragraphes courts restent courts).
3. Éditer chaque scène : texte, personnage, émotion, intensité, débit et prompt visuel.
4. Générer séparément audio et/ou image, écouter et visualiser. La régénération modifie exclusivement la révision du composant demandé. Enregistrer les modifications avant le rendu.
5. Générer la vidéo. Un job asynchrone assemble et réutilise les médias en cache.
6. Télécharger `video.mp4`, `subtitles.srt`, `chapters.txt`, `chapters.ffmeta`, `metadata.json`.

## Architecture

```mermaid
flowchart LR
  UI[Studio Web] --> API[FastAPI]
  API --> DB[(SQLite WAL)]
  API --> Q[(Valkey AOF / RQ)]
  Q --> W[Worker CPU]
  W --> L[Workspace HTTPS / Rules / Ollama / Google CLI]
  L --> WS[Workspace :55662, Google AI CLI]
  W --> T[Piper / eSpeak / command]
  W --> I[Procedural / Assets / command]
  T --> C[(Cache local)]
  I --> C
  C --> V[FFmpeg + FFprobe]
  V --> O[MP4 / SRT / chapters / metadata]
  W --> DB
```

```
app/
  main.py                 API, validation, import, téléchargement
  db.py                   état SQLite et transactions
  queueing.py             RQ, réconciliation des jobs
  tasks.py                orchestration et progression
  imports.py              TXT/EPUB ordonné
  providers/
    llm.py                découpage, règles, Google AI CLI, Ollama
    tts.py                Piper, eSpeak, commande locale, modulation
    image.py              illustrations originales, assets, commande locale
    video.py              clips, sous-titres, loudnorm, MP4
  static/                 interface studio
scripts/worker.sh         modèles puis worker
scripts/init_workspace.py création des secrets et TLS internes
start.sh                  lancement, mise à niveau et diagnostic
tests/                    tests unitaires, média et HTTP E2E
docker-compose.yml
.env.example
```

## Providers

### Voix et émotions

Piper 1.9.0 utilise ONNX Runtime CPU. Français SIWIS, anglais LJ Speech, arabe jordanien Kareem medium. Kareem medium est préinstallée au build Docker ; au premier démarrage le worker télécharge les autres modèles si absents et complète les anciens volumes. Préinstaller les fichiers .onnx et .onnx.json dans le volume voices si le serveur est hors ligne. La voix ar_JO-kareem-medium est installée automatiquement, même si PIPER_VOICE_AR n’est pas spécifiée ; aucune bascule silencieuse vers eSpeak en mode Piper. Une deuxième voix Piper par langue est configurable avec PIPER_CHARACTER_FR/EN/AR. Aucun clonage vocal.

Le panneau **Catalogue de voix** charge l’index officiel [voices.json](https://huggingface.co/rhasspy/piper-voices/blob/main/voices.json), avec cache local de 24 h et repli hors ligne. Filtre langue, recherche, taille estimée, état installé, installation asynchrone RQ et suivi. Les modèles et fichiers de configuration sont téléchargés dans un répertoire temporaire, puis déplacés atomiquement dans /models. Aucun wget nécessaire. La file d’installation partage le worker : si un rendu est actif, attendre son tour. Chaque scène possède un menu des voix installées ; « Appliquer la voix au personnage » affecte toutes les scènes portant le même nom. La sélection individuelle peut ensuite être modifiée. Changer de voix ou de prosodie invalide le cache narration, changer d'ambiance ne le fait pas. Un ancien projet sans ces champs reste compatible. Vérifier la licence de chaque voix avant usage commercial.

Les sept émotions sont neutre, heureux, nerveux, triste, en_colere, tendu, sarcastique. Une modulation post-TTS agit sur la vitesse, le pitch (indépendamment du débit), l'EQ et les silences ; l'intensité interpole les réglages. Les profils demandés v4 utilisent un pitch jusqu’à ±3,5 demi-tons, des vitesses 0,80–1,28 avant intensité, des pauses jusqu’à 0,55 s et une EQ présence jusqu’à +7 dB, avec une variation de contour par réplique. Les règles locales ajustent désormais l’intensité selon l’émotion, les répétitions, les termes emphatiques et la ponctuation. Un bouton « Recalibrer intensités » recalcule intensité et débit des scènes existantes sans changer leurs textes, voix ni émotions. Ce traitement reste une modulation post-TTS, pas un modèle neuronal émotionnel natif. Les répliques sont découpées en unités de 35 mots au maximum ; les timestamps proviennent de la durée réelle du PCM, pas d'un alignement phonème à phonème.

`TTS_PROVIDER=espeak` permet un mode rapide sans modèles, moins naturel. `TTS_PROVIDER=command` exécute un wrapper local administrateur : `TTS_COMMAND=/opt/tts-wrapper --text {text_file} --output {output} --emotion {emotion} --language {language} --speaker {speaker}`. Le wrapper doit écrire un WAV. Un moteur expressif CPU (Bark, StyleTTS2, XTTS si licence appropriée) peut être installé séparément ; aucune intégration native, aucun modèle lourd inclus. Ne pas utiliser XTTS pour une exploitation commerciale sans vérifier sa licence.

### Illustrations

Le mode procédural génère de nouvelles compositions vectorielles raster originales (relief, ciel, forêt, silhouettes urbaines, palette émotionnelle), semées par scène/prompt/révision. Ce ne sont pas des images diffusion photoréalistes et la compréhension visuelle est limitée à des règles simples. Aucun réseau ni asset tiers nécessaire.

`IMAGE_PROVIDER=assets` choisit des images dans /data/assets par mots-clés du nom de fichier, sinon repli procédural. Fournir uniquement des images libres ou autorisées. Exemple : `docker compose cp ./assets worker:/data/assets`.

`IMAGE_PROVIDER=command` permet de brancher un wrapper CPU local, par exemple stable-diffusion.cpp compilé sans CUDA :
`IMAGE_COMMAND=/opt/sd-wrapper --prompt {prompt} --output {output} --seed {seed}`.
Ce wrapper est à installer et monter par l'administrateur (Compose override) ; il doit écrire un PNG. Résolution suggérée 512×512 ou 768×448 et upscaling simple. Le mode diffusion n'est pas installé par défaut. Les poids peuvent avoir des restrictions différentes du logiciel.

### Ambiances sonores locales

Huit ambiances non musicales : atmosphère de pièce, pluie, orage lointain, forêt nocturne, feu, vent du désert, souffle sombre, pas stylisés. « Automatique » choisit une ambiance selon le texte et l’émotion, « Silence volontaire » désactive le son. Google AI peut aussi décider d'un silence intentionnel. Les sons originaux sont générés localement à partir de bruit filtré (FFmpeg) et restent stylisés, pas des enregistrements réalistes. Les fichiers générés v3 résident dans /data/assets/ambience/.generated-v3 ; un WAV dans /data/assets/ambience portant le même nom est utilisé en priorité afin de préserver les fichiers personnels existants. Noms : room_tone.wav, rain.wav, thunder.wav, night_forest.wav, fireplace.wav, desert_wind.wav, suspense.wav, footsteps.wav. Remplacer par un fichier dûment licencié en PCM 16 bits mono 48 kHz, maximum 10 min. Les sons procéduraux originaux sont utilisables librement sous CC0 dans la mesure permise par la loi ; le code reste GPL-3.0.

**Mix v3 :** le curseur 0–50 % représente un rapport RMS à la parole active (20 % ≈ −14 dB relatifs), non plus un gain arbitraire sur une piste souvent très faible. Les pistes sont calibrées, limitées en crête, bouclées, puis fondues entre scènes sans déplacer la narration. FFmpeg amix + limiteur combine les pistes avant normalisation LUFS. Un WAV d'ambiance silencieux déclenche une erreur explicite plutôt qu'un faux succès. Un aperçu « Voix + ambiance (30 s) » utilise le même mixer, disponible dès que la voix est générée. Le rapport audio_mix dans metadata.json indique la version du mix, les pistes utilisées et leurs niveaux RMS mesurés/calibrés par scène avant encodage.

**Migration :** avant v3, les règles locales donnaient systématiquement ambience=none, sans marqueur permettant de distinguer un silence volontaire d'une valeur par défaut. Ce cas ancien est interprété comme « Automatique » ; pour conserver un silence volontaire, sélectionner de nouveau « Silence volontaire » et enregistrer (ou volume 0). Les nouveaux silences explicites sont conservés. Le bouton « Ambiances auto » réapplique les ambiances automatiques à toutes les scènes après confirmation. Les anciens MP4 ne sont pas modifiés : relancer un rendu. Le cache TTS a changé de version et l'interface avertit lorsqu'un MP4 est antérieur au mix v3.

### LLM facultatif

```bash
# Dans .env : LLM_PROVIDER=ollama
docker compose --profile llm up -d --build
docker compose exec ollama ollama pull qwen2.5:1.5b
```

Ollama reçoit uniquement les passages et produit des annotations JSON validées ; le texte source n'est pas réécrit. GPU désactivé dans les requêtes. En cas d'erreur, les règles locales reprennent les annotations restantes. L'analyse heuristique est approximative ; relire les dialogues et émotions.

### Directeur artistique Google AI Search CLI (sans clé API)

```dotenv
LLM_PROVIDER=google_ai
INSTALL_GOOGLE_AI=1
GOOGLE_AI_TIMEOUT=150
GOOGLE_AI_MIN_INTERVAL=5
GOOGLE_AI_MAX_REQUESTS=100
GOOGLE_AI_ATTEMPTS=2
GOOGLE_AI_FAILURE_LIMIT=3
```

Le worker Docker installe Node.js 22, Camoufox/Firefox headless, Playwright et les dépendances Linux, puis télécharge [KevCui/google-ai-search-cli](https://github.com/KevCui/google-ai-search-cli/tree/28db72a9ea661fc09ebf4001894e9f602c6e60c6) à un commit précis, avec vérification SHA-256. Le script est accessible via /usr/local/bin/gai. Il n'est pas copié dans ce dépôt : aucune licence explicite n'a été trouvée dans le dépôt amont à ce commit ; vérifier les droits avant toute redistribution de l'image contenant ce script. Le projet VULNEXIA reste GPL-3.0.

 Pour un build entièrement local côté analyse, utiliser INSTALL_GOOGLE_AI=0 et LLM_PROVIDER=rules (ou ollama).

Chaque scène est envoyée au CLI avec un contexte limité et les voix installées, sans clé ni compte configurés dans VULNEXIA. Le JSON extrait de la réponse texte est validé : personnage, voix installée, émotion, intensité, débit, prompt visuel anglais/français, ambiance et volume. Le texte de narration original n'est pas modifié. Les voix des personnages récurrents sont conservées. Timeout, intervalle minimal, budget de requêtes par projet et nettoyage du groupe de processus navigateur protègent le worker. Une réponse mal formée, incomplète ou un timeout peut être retenté (2 tentatives au total par défaut, au maximum 3). Après échec, les règles locales traitent la scène concernée et Google AI reprend à la suivante. Après 3 scènes consécutives en échec, en cas de refus d'accès ou de limitation explicite, d'erreur du CLI, ou de budget local atteint, le projet continue en règles locales sans tenter de contourner le blocage. Le budget compte toutes les requêtes, y compris les tentatives. Une réponse JSON valide avec les champs narratifs essentiels peut conserver ses annotations même si certaines données audio facultatives manquent ; les valeurs locales de secours sont signalées. L'interface affiche la provenance, le nombre de requêtes et la cause par scène, ainsi qu'un résumé global. Les logs du worker contiennent un code de diagnostic, sans texte du livre ni réponse brute. Le bouton « Réanalyser les scènes locales » reprend uniquement les scènes de provenance rules et conserve leurs textes, identifiants, ainsi que les scènes déjà analysées par Google AI. Les annotations des scènes locales réussies sont remplacées ; celles qui échouent de nouveau restent inchangées sauf diagnostic. Un rendu existant est invalidé si une annotation est remplacée.

**Important :** ce CLI utilise une interface web tierce, non une API officielle stable. L'accès sans connexion, le format des réponses, la disponibilité, les limitations et les conditions du service peuvent évoluer ; le fonctionnement en ligne n'est pas garanti. Le service reste externe et propriétaire ; ni Google Search ni son modèle ne deviennent open-source par cette intégration. **Le texte de chaque passage et un contexte limité sont transmis à Google**, potentiellement dans l'URL de recherche. N'utiliser que des textes que vous êtes autorisé à transmettre. Pour la confidentialité ou un serveur hors ligne après installation, choisir rules ou Ollama. Les anciens LLM_PROVIDER=auto, gemini ou omniroute basculent sur rules ; choisir explicitement google_ai pour activer le réseau. Supprimer les anciennes variables de clés de .env.

Test manuel, avec un passage fictif uniquement (nécessite Internet ; aucune connexion à Google exigée par le studio) :

```bash
docker compose exec worker python scripts/check_google_ai.py
# Pour tester trois scènes fictives :
docker compose exec worker python scripts/check_google_ai.py --multi
```

Après modification des variables : `docker compose up -d --force-recreate web worker`.

**Mise à jour du code sans reconstruire le navigateur** (si les images V4 sont déjà présentes et que les dépendances n'ont pas changé) : mettre à jour les fichiers du dépôt, garder .env et les volumes, puis lancer :

```bash
docker compose -f docker-compose.yml -f compose.source.yml up -d --no-build --force-recreate --no-deps web worker
```

Cet override monte app/ et scripts/ en lecture seule. Réutiliser les deux fichiers Compose pour les recréations tant que les images ne sont pas mises à jour. Pour revenir au déploiement standard, reconstruire les images puis lancer Compose sans l'override. Les couches de dépendances sont désormais placées avant le code applicatif dans le Dockerfile, pour permettre leur réutilisation lors des prochains builds.

## Vidéo et synchronisation

H.264, 1920×1080, 30 fps, yuv420p, AAC stéréo 48 kHz 192 kb/s, MP4 faststart. Ken Burns et fondus croisés visuels de 0,35 s au maximum entre illustrations (sans chevauchement audio, pour conserver les durées exactes). Les clips sont encodés indépendamment ; audio PCM assemblé et complété à la frontière exacte de chaque frame. Loudnorm deux passes, cible -16 LUFS par défaut (modifier LOUDNESS_LUFS=-14 si souhaité), true peak -1.5 dBTP. SRT externe, timestamps mesurés par réplique. Chapitres MP4 intégrés et texte YouTube exporté. YouTube exige notamment des chapitres suffisamment longs : fusionner les très courts chapitres si nécessaire. Mix d’ambiance non musicale facultatif. Le rendu manuel ne publie rien ; la publication via Postiz est facultative et réservée à la chaîne autonome sur develop.

## Ressources et exploitation

| Mode | CPU conseillé | RAM estimée |
|---|---:|---:|
| Heuristiques + Piper + illustrations | 4 vCPU | 4–6 Go |
| Même pipeline + Google AI CLI (navigateur CPU) | 4 vCPU | 4–6 Go |
| Même pipeline + Ollama 1.5B | 6–8 vCPU | 8–12 Go |
| Diffusion CPU (wrapper externe) | 8+ vCPU | 16+ Go |

Estimations non benchmarkées ; le rendu 1080p et les modèles dépendent fortement du processeur. Prévoir un volume de dizaines de Go pour des livres longs : PCM 48 kHz mono ~346 Mo/heure, plus les clips et le MP4. Une seule instance worker par défaut ; ne pas scaler sans audit des ressources et des verrous. CPU_THREADS, WORKER_CPUS et WORKER_MEMORY dans .env contrôlent FFmpeg et les limites Compose. OMP/BLAS limités à 2 threads dans l'image, les limites cgroup s'appliquent aux modèles. Ajuster JOB_TIMEOUT et COMMAND_TIMEOUT pour les livres longs. Les commandes de génération ont des timeouts distincts. Aucune pagination du texte vers une API externe ; chaque scène est annotée indépendamment ; liste projets paginée via offset/limit.

Les jobs ont deux nouvelles tentatives RQ (10/30 s) et des identifiants uniques. SQLite réserve une opération par projet avant l'enqueue. Cache par hash de contenu et révision, renommages atomiques pour les médias, état de rendu invalidé si les scènes changent. Après un incident, cliquer Relancer quand l'état échoue ; l'état est réconcilié avec RQ lors de la consultation. Les clips terminés sont réutilisés. Un crash brutal peut mener à un job abandonné après le nettoyage de RQ ; la reprise n'est pas une garantie de disponibilité continue. En cas de changement de modèle, d'assets ou de wrapper, incrémenter TTS_CACHE_VERSION/IMAGE_CACHE_VERSION. Le cache est conservé : surveiller l'espace disque, sauvegarder les volumes studio-data/voices et arrêter les services avant nettoyage manuel.

```bash
docker compose ps
docker compose logs -f worker
docker compose restart worker
docker compose down    # conserve les volumes
```

## Tests

```bash
# Avec Docker
docker compose run --rm --no-deps web python -m unittest discover -s tests -p 'test_*.py' -v
# Test E2E réel, nécessite le service démarré, FFprobe installé sur l'hôte
python tests/e2e.py
```

Le test média local utilise Flite pour produire une vraie parole de test et vérifie format, AAC, durée, chapitres et SRT. Les régressions v3 mesurent aussi pitch et durée à partir d’un signal DSP, le gain RMS de fonds très faibles, et décodent le MP4 final pour vérifier que l’ambiance reste audible pendant une pause de la narration, comparée au rendu sans fond. Le test HTTP vérifie la file d'attente et Piper réel si configuré par défaut. GitHub Actions exécute deux variantes Compose : eSpeak (sans téléchargement de modèle vocal à l'exécution) et Piper (téléchargement des voix), puis lance le test HTTP dans chacune.

## Licences, confidentialité, droits

Le code est GPL-3.0. Piper GPL-3.0, RQ BSD, Valkey BSD, Pillow HPND, FFmpeg selon configuration, eSpeak GPL. Les modèles et datasets ont des licences distinctes : vérifier les model cards et conserver les attributions (SIWIS dataset CC BY 4.0, LJ Speech dataset domaine public, [SIWIS model card](https://huggingface.co/rhasspy/piper-voices/blob/main/fr/fr_FR/siwis/medium/MODEL_CARD), [LJ Speech model card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/ljspeech/medium/MODEL_CARD)). Ne pas utiliser de modèles avec des conditions incompatibles avec votre usage. Les livres, traductions, illustrations et voix doivent être autorisés pour la création et la publication. Le texte reste dans le volume local avec rules ; transmis à Ollama ou à Google Search uniquement si le provider correspondant est activé. Les projets sont accessibles à tout utilisateur autorisé du studio.

Références : [Piper CPU CLI](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md), [RQ retries](https://python-rq.org/docs/exceptions/), [FFmpeg filters](https://ffmpeg.org/ffmpeg-filters.html).

## Mise à jour v2

Depuis un clone existant :

```bash
git pull --ff-only
# Ne pas écraser .env : ajouter les nouvelles variables à la main.
# BIND_IP=0.0.0.0 et STUDIO_PASSWORD=<mot de passe fort>
# PIPER_VOICE_AR=ar_JO-kareem-medium
docker compose up -d --build --force-recreate
docker compose logs -f worker
```

Les volumes SQLite, projets, cache et voix sont conservés. Ne pas utiliser `docker compose down -v` sur un serveur de production. Les anciens rendus déjà exportés restent disponibles ; effectuer un nouveau rendu pour bénéficier des nouveaux réglages. Le test E2E CI inclut ambiances, installation d’une voix officielle à la demande et narration arabe réelle avec Piper (la variante eSpeak n'effectue pas ce test arabe). Google AI utilise des réponses simulées dans les tests unitaires ; un job séparé construit l'image worker et vérifie le lancement du navigateur sur une page locale, sans dépendre de la disponibilité de Google Search.

## Mise à jour v4 — Google AI CLI et rendu immersif

Après git pull, conserver .env et les volumes. Pour le nouveau directeur artistique, ajouter LLM_PROVIDER=google_ai et INSTALL_GOOGLE_AI=1, supprimer les anciennes clés Gemini/OmniRoute, puis docker compose up -d --build --force-recreate. En cas d'indisponibilité du CLI, les règles locales enrichies restent opérationnelles. Sur un ancien projet, « Recalibrer intensités » ajuste les valeurs existantes, « Ambiances auto » permet de remplacer les choix de fond, puis « Générer la vidéo » produit un nouveau MP4. Pour une nouvelle analyse Google AI complète, utiliser « Analyser » (confirmation requise, recrée les annotations). Les anciens exports ne sont pas retouchés automatiquement.

Les workflows réussis mettent à disposition les MP4, SRT et rapports générés (échantillons français et arabe Piper) dans les artifacts GitHub Actions pendant 7 jours pour permettre une vérification à l’écoute.

## Directeur artistique via VULNEXIA AI Workspace

Le fournisseur `LLM_PROVIDER=workspace` utilise l'API HTTPS v1 de
[VULNEXIA AI Workspace](https://github.com/Cy6er-Guy/Vulnexia-AI-Workspace).
Compatibilité vérifiée contre le code de l'API au commit
`93872a257e9e86fcd6acce0ea6bd9baa95d85b89` : GET /api/v1/health,
POST /api/v1/conversations puis POST /api/v1/ask avec Bearer et
X-Vulnexia-Request: 1. Pas de Node.js ni de navigateur nécessaire dans
Audiobook Studio pour ce mode. Workspace conserve son propre moteur distant.
Aucune clé Gemini n'est nécessaire, mais le jeton **local** de Workspace est obligatoire.

Chaque analyse ouvre une conversation séparée, sans historique ni pièces jointes,
pour annoter les scènes une à une. Le contexte des personnages reste limité.
Les prompts et réponses sont conservés dans Workspace ; ils peuvent être transmis
à Google par son moteur. N'envoyez que les textes autorisés. Les conversations
créées restent visibles dans Workspace et ne sont pas supprimées automatiquement.
La réponse est validée et la narration n'est jamais réécrite. Les erreurs
d'authentification, de service, de TLS et de transport interrompent l'usage de
Workspace pour le reste du job, avec repli local explicite. Une réponse complète
mais invalide ou partielle signalée peut être retentée ; une requête HTTP dont
le résultat est ambigu n'est pas rejouée automatiquement. Aucun basculement
automatique vers le CLI direct en cas de blocage du service. Le provider
`google_ai` reste sélectionnable manuellement, indépendamment de Workspace.
Le budget et l'intervalle sont propres au job, pas aux autres clients Workspace.
La limite API de 4000 caractères est respectée ; un prompt hors limite est rejeté
avec diagnostic. La disponibilité du moteur sous-jacent n'est pas garantie.

### Workspace intégré à la stack (par défaut)

Le dépôt GitHub Workspace est privé ; Docker ne peut pas le récupérer sans
authentification. Le service `workspace` est construit à partir d’une copie locale
des seuls fichiers nécessaires, issue de votre checkout/ZIP Workspace compatible
avec l’API v1 documentée ci-dessus. Il écoute sur le port interne **55662**, publié sur
`127.0.0.1:55662` par défaut. L'installation Workspace indépendante sur 55661
n'est ni modifiée ni arrêtée. Un nouveau stockage Workspace indépendant est créé.

Le service ponctuel `workspace-init` (état Exited 0 attendu) prépare quatre
volumes nommés : données, certificat/clé, secrets serveur, certificat public
et jeton API pour le worker. Pas de clé privée ni de mot de passe admin exposés
au worker. Les jetons et certificats sont générés automatiquement et conservés
lors des redémarrages. Le certificat couvre workspace, localhost et 127.0.0.1.
La vérification TLS et l'authentification restent actives. En cas d'expiration
du certificat, sauvegarder les volumes puis renouveler ensemble certificat
et clé dans workspace-certs et relancer workspace-init avant Workspace.
Le worker attend la santé de Workspace ; le contrôle de santé ne contacte pas Google.

```dotenv
LLM_PROVIDER=workspace
INSTALL_GOOGLE_AI=0
WORKSPACE_BIND_IP=127.0.0.1
WORKSPACE_PORT=55662
WORKSPACE_CPUS=2
WORKSPACE_MEMORY=3g
```

Compose impose l'adresse interne `https://workspace:55662/api/v1` et les chemins
de certificat/jeton montés en lecture seule. Les anciennes variables
WORKSPACE_API_URL, WORKSPACE_CA_FILE, WORKSPACE_TOKEN_FILE (y compris les
valeurs vides) sont écrasées dans le worker ; aucune copie manuelle de fichiers.
Le fichier compose.workspace.yml reste un override vide pour compatibilité
avec les anciennes commandes. Les anciens fichiers workspace-ca.pem et
workspace-secrets locaux ne sont plus utilisés.

### Préparer les sources privées de Workspace

Le lanceur cherche automatiquement `./workspace-source` puis
`../../AI_local/Vulnexia-AI-Workspace-main` ou `../../AI_local/Vulnexia-AI-Workspace`.
Si votre dépôt privé est ailleurs, indiquez son dossier local (pas son URL) :

```bash
bash start.sh prepare-workspace /chemin/vers/Vulnexia-AI-Workspace-main
# Ou directement :
WORKSPACE_SOURCE_DIR=/chemin/vers/Vulnexia-AI-Workspace-main bash start.sh up
```

Si Workspace n'est pas encore téléchargé, récupérer son ZIP depuis votre compte
GitHub autorisé et l'extraire dans workspace-source/ ou un autre dossier local.
Le lanceur copie exclusivement les fichiers Docker, Python et frontend requis
dans workspace-build-context/. Ce dossier et workspace-source/ sont ignorés par
Git et exclus du contexte de build Studio. Aucune base, clé, certificat, mot de
passe, .env, token GitHub ou historique Git n'est copié. Le dépôt privé n'est pas
redistribué. Les dépendances publiques de Workspace (navigateur et paquets)
restent téléchargées au build. Les CI publiques utilisent un serveur HTTPS
simulé pour vérifier la topologie, non le moteur Workspace privé.

Installation neuve : copier .env.example, définir STUDIO_PASSWORD, puis :

```bash
bash start.sh up
bash start.sh check
bash start.sh test-ai
```

### Mise à niveau sans reconstruire les images Studio existantes

Mettre à jour le code (git pull --ff-only ou extraire le nouveau ZIP par-dessus
les fichiers, sans écraser .env). Depuis le répertoire existant :

```bash
bash start.sh upgrade
```

Le script sauvegarde .env, active Workspace, désactive l'installation du CLI
dans le worker et construit uniquement Workspace. Il réutilise les images web
et worker existantes avec compose.source.yml, sans supprimer les volumes
studio-data, voices ou queue-data. La première construction de Workspace
télécharge encore son propre navigateur ; prévoir de l'espace disque.
Une installation neuve ou si les images Studio ne sont pas présentes nécessite
`bash start.sh up`. Attention : après upgrade, continuer à utiliser
compose.source.yml lors des recréations jusqu'à un rebuild complet du Studio.

```bash
bash start.sh status
bash start.sh check
bash start.sh test-ai
bash start.sh logs
```

Pour ouvrir l'interface Workspace à distance, préférer un tunnel
`ssh -L 55662:127.0.0.1:55662 utilisateur@serveur` puis
https://localhost:55662. Le certificat auto-signé doit être vérifié et approuvé
sur le client ; le mot de passe généré se consulte localement avec
`bash start.sh workspace-password`. Ne pas exposer les identifiants.
Le port publié est personnalisable par WORKSPACE_PORT, sans modifier l'URL interne.

Le test de santé vérifie le réseau interne, TLS et l'authentification. Le test
IA envoie trois passages fictifs au moteur et peut échouer si Google est
indisponible. Dans ce cas, les règles locales restent disponibles et les scènes
peuvent être réanalysées ultérieurement. Workspace consomme environ 3 Go de RAM
au maximum par défaut, en plus du worker (4 Go). Le projet ne supprime pas
automatiquement l'instance indépendante ou ses données.


### Diagnostic des réponses IA (API saine mais annotations invalides)

Lorsque `bash start.sh check` réussit alors que l'analyse tombe en règles
locales, TLS et l'authentification fonctionnent, mais la génération ou le
format de réponse de Google peut être en cause. Workspace demande d'abord
des champs explicites sur huit lignes (plus adaptés au Markdown du mode
Recherche), puis un objet JSON compact lors de la deuxième tentative.
Avec `WORKSPACE_ATTEMPTS=3` (conseillé pour les cycles autonomes), une troisième
réponse compacte demande uniquement les cinq champs essentiels sous forme
`clé=valeur`. Les valeurs audio facultatives utilisent les valeurs de secours
existantes et sont signalées ; aucune scène ne change de provenance si ses
champs essentiels sont invalides. Le budget, les intervalles minimaux, le
circuit de sécurité et les erreurs non rejouables restent inchangés.
Le parseur valide les cinq champs essentiels, accepte les objets JSON,
les champs Markdown explicites (y compris les tableaux à deux colonnes) et
les variantes de clés françaises. Une réponse incomplète ou sans valeurs
explicites reste rejetée ; aucune annotation IA n'est inventée.
Les timeouts du moteur Workspace et ses erreurs d'occupation sont distingués
lorsqu'ils figurent dans la réponse API. Pas de replay d'un timeout ambigu.

Pour examiner la réponse brute, uniquement sur un passage fictif :
```bash
docker compose exec -T worker python scripts/check_workspace_ai.py --raw
```
Le diagnostic affiche au maximum 4000 caractères par réponse reçue, jamais
les en-têtes ou le jeton API. Ne pas publier de réponses issues de vrais livres.
Les logs normaux restent sans texte du livre ni réponse brute.

## Chaîne autonome (branche develop)

Le menu **Chaîne autonome** (`/autopilot`) permet de définir un thème de fiction originale, la langue, le style, les durées, le nombre de publications par jour (1–12), l'heure de départ, le fuseau et la chaîne YouTube. Le scheduler CPU léger conserve ses créneaux dans SQLite et utilise la file RQ existante. Il est désactivé tant que vous ne l'activez pas. Une seule production est active à la fois.

- **Classique** : 1920×1080 ; **Short** : 1080×1920, 15–60 s.
- **Les deux** : alternance de créations indépendantes ; **vidéo + extrait** : une vidéo longue puis un extrait de scènes complètes à la publication suivante. Les créneaux comptent les publications, pas les lots. Les Shorts conservent le cadrage complet sur un fond flouté.
- Le rendu procédural donne des illustrations stylisées, pas des images photoréalistes ; le style change les couleurs et le traitement de l'image. Le provider image externe local existant reçoit également le style.
- Workspace écrit et relit le récit par blocs, puis annote toutes les scènes. Une annotation locale de secours, une validation éditoriale non concluante ou un contrôle technique échoué bloque l'envoi. La durée visée est approximative (tolérance 25 %, minimum 10 s ; Short limité à 60 s). Contrôles : décodage intégral, dimensions, cadence, codecs, durée, LUFS. Aucun contrôle IA ne garantit la conformité éditoriale, les droits ou la monétisation.
- Les créneaux sont espacés entre l'heure choisie et minuit, heure locale. Un créneau raté de plus de 45 minutes n'est pas rattrapé ; un rendu lent ne déclenche pas de rafale. Les incidents nécessitent une vérification puis une clôture dans l'historique. Une réponse de publication non confirmée n'est jamais renvoyée automatiquement.
- Le bouton **Lancer un test local** ne publie jamais. Les modes Postiz sont brouillon et programmation automatique, avec autorisation explicite. Le statut « scheduled » confirme uniquement la création du post dans Postiz, pas son acceptation par YouTube. Contrôler le calendrier et les retours YouTube dans Postiz.

### Incident « Annotations IA incomplètes ; publication bloquée »

Ce message signifie qu'au moins une scène n'a pas reçu d'annotation Workspace
valide, ou que le fournisseur configuré est incorrect. Il intervient avant le
rendu et l'envoi à Postiz, même en mode test local. Il ne prouve pas une panne
de l'API Postiz. Depuis la correction du rapport d'annotations, le manuscrit,
les scènes et leurs causes sont enregistrés dans le projet ; l'historique
affiche le nombre de scènes validées, les requêtes et les codes d'erreur.
Le lien **Ouvrir le projet** permet de consulter et réanalyser manuellement les
scènes locales sans perdre le texte. Les anciennes productions qui n'avaient
pas enregistré leurs scènes peuvent nécessiter une nouvelle analyse du projet.
Une réanalyse manuelle ne relance pas automatiquement une publication.

Pour les erreurs de format (`invalid_json`, `invalid_fields`, `incomplete`),
configurer dans `.env` :

```dotenv
LLM_PROVIDER=workspace
WORKSPACE_ATTEMPTS=3
WORKSPACE_MIN_INTERVAL=5
WORKSPACE_MAX_REQUESTS=100
```

Ne pas augmenter le budget pour contourner une limitation du fournisseur.
Une erreur d'authentification, de transport ambigu, de moteur ou de limitation
ne déclenche pas de nouvelle requête automatique ; vérifier d'abord la cause.

```bash
docker compose exec -T worker printenv LLM_PROVIDER WORKSPACE_ATTEMPTS
docker compose logs --since=30m worker | grep -Ei 'workspace scene=|Autopilot .*annotation'
bash start.sh check
bash start.sh test-ai
```

Après mise à jour des sources et modification du fichier `.env`, arrêter
d'abord les cycles dans l'interface et attendre les travaux en cours.
Pour réutiliser les images existantes :

```bash
docker compose -f docker-compose.yml -f compose.source.yml up -d --no-build --no-deps --force-recreate web worker autopilot
```

Clôturer l'incident après vérification, puis lancer un nouveau test local.
La publication reste interdite si toutes les annotations Workspace n'ont pas
été validées. Le troisième format ne garantit pas la disponibilité du moteur.

### Postiz intégré au même projet Compose

Les captures de ce guide sont des exemples publics de la documentation officielle Postiz (voir [sources et licence](docs/screenshots/postiz/SOURCES.md)). Elles ne montrent pas les données ni les comptes de l'installation de recette. Les écrans Google peuvent changer d'apparence.

`bash start.sh up` initialise les secrets une seule fois puis démarre aussi Postiz, PostgreSQL, Redis, Temporal, PostgreSQL Temporal et Elasticsearch. Le port Postiz est **45678**, lié à 127.0.0.1 par défaut ; aucun port de base de données ni Temporal n'est publié. Le réseau privé dédié ne contient que les dépendances Postiz. Les volumes existants du Studio ne sont pas supprimés. Prévoir plusieurs Gio de stockage et de RAM supplémentaires ; contrôler `df -h /`, `free -h` et les logs avant utilisation. Le tag d'image Postiz officiel est configurable via `POSTIZ_IMAGE` (par défaut latest comme dans le Compose amont).

```bash
bash start.sh up
docker compose ps -a
docker compose logs --tail=100 postiz postiz-temporal
# Accès depuis un poste client par tunnel SSH :
# ssh -L 45678:127.0.0.1:45678 utilisateur@serveur
```

Ouvrir http://localhost:45678 via le tunnel. Si vous avez utilisé l'ancien installateur, les anciens volumes appartiennent à un autre projet Compose : ils ne sont ni supprimés ni migrés automatiquement. Sauvegarder ces données et arrêter l'ancien projet avant d'utiliser le même port ; la nouvelle stack possède une base séparée. Ne jamais utiliser `down -v` pour une mise à jour.

#### 1. Premier compte Postiz et accès réseau

Modifier le fichier `.env` existant, sans écraser ses secrets générés par
`start.sh`. Pour une première inscription via un tunnel SSH :

```dotenv
POSTIZ_PORT=45678
POSTIZ_BIND_IP=127.0.0.1
POSTIZ_PUBLIC_URL=http://localhost:45678
POSTIZ_DISABLE_REGISTRATION=false
POSTIZ_NOT_SECURED=true
```

```bash
bash start.sh up
# Depuis votre poste client :
ssh -L 45678:127.0.0.1:45678 utilisateur@serveur
```

Ouvrir http://localhost:45678, créer un compte local avec une adresse e-mail
et un mot de passe unique, puis se connecter. Fermer ensuite les inscriptions
(`POSTIZ_DISABLE_REGISTRATION=true`). Les identifiants du Studio et de Postiz
sont indépendants. L'inscription/connexion locale ne nécessite pas les
identifiants Google de YouTube. Le bouton de connexion Google à Postiz est
distinct de l'ajout d'une chaîne YouTube depuis un compte Postiz déjà ouvert.

Pour accéder au port personnalisé depuis le réseau, `POSTIZ_BIND_IP=0.0.0.0`
publie le port hôte sur toutes les interfaces IPv4. Le script de démarrage
refuse cette configuration tant que les inscriptions ne sont pas fermées.
**En production, préférer un reverse proxy HTTPS avec un certificat valide,
le port 45678 restant sur loopback, ou filtré par le pare-feu OVH.**

Exemple recommandé (adapter le DNS à votre domaine et configurer le proxy
avant de modifier l'URL) :

```dotenv
POSTIZ_PORT=45678
POSTIZ_BIND_IP=127.0.0.1
POSTIZ_PUBLIC_URL=https://postiz.example.com
POSTIZ_DISABLE_REGISTRATION=true
POSTIZ_NOT_SECURED=
```

Le proxy relaie l'ensemble des routes vers `http://127.0.0.1:45678`, conserve
l'hôte public et transmet les en-têtes `X-Forwarded-Proto`,
`X-Forwarded-Host` et `X-Forwarded-For`. Voir la rubrique Reverse proxies / Nginx dans la
[documentation Postiz](https://docs.postiz.com/).

Pour un **test HTTP provisoire sur réseau de confiance**, une configuration
`POSTIZ_BIND_IP=0.0.0.0`, `POSTIZ_PUBLIC_URL=http://serveur.example.com:45678`,
`POSTIZ_DISABLE_REGISTRATION=true`, `POSTIZ_NOT_SECURED=true` est également
possible si le pare-feu limite réellement l'accès. `POSTIZ_NOT_SECURED=true`
autorise le fonctionnement des cookies en HTTP ; ce n'est pas une solution
de production, et cela ne modifie pas les règles OAuth de Google. Ne pas
transmettre de mots de passe, cookies ou jetons en HTTP sur Internet.
Pour HTTPS, laisser cette variable vide, plutôt que la définir à `false`.

Compose dérive automatiquement `MAIN_URL`, `FRONTEND_URL` et
`NEXT_PUBLIC_BACKEND_URL` de `POSTIZ_PUBLIC_URL` (suffixe `/api` pour la
dernière). Ne pas ajouter de slash final. `BACKEND_INTERNAL_URL` reste
`http://localhost:3000` **dans le conteneur Postiz**. Ne pas le remplacer
par l'adresse publique ou le port hôte.

Pour appliquer une modification de la configuration Postiz sans reconstruire
les images ni supprimer les volumes :

```bash
docker compose config --quiet
docker compose up -d --no-deps --force-recreate postiz
docker compose ps postiz
```

Si le déploiement emploie `compose.source.yml` après `start.sh upgrade`,
conserver les mêmes fichiers Compose pour les recréations des services Studio.

#### 2. Google Cloud : créer le projet et activer les API AVANT la connexion

La configuration du directeur artistique Workspace est indépendante d'OAuth
YouTube. Pour publier via Postiz, il faut autoriser l'accès à sa propre chaîne
Google ; aucune API IA payante n'est obligatoire.

1. Dans [Google Cloud Console](https://console.cloud.google.com/), créer ou
   sélectionner un projet dédié.
2. Sélectionner ce **même projet** et activer les trois API :
   - [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com)
     — obligatoire pour lister les chaînes et envoyer les vidéos.
   - [YouTube Analytics API](https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com)
     — statistiques de performance.
   - [YouTube Reporting API](https://console.cloud.google.com/apis/library/youtubereporting.googleapis.com)
     — requise par la procédure de configuration Postiz.
3. Vérifier leur état dans [API et services activés](https://console.cloud.google.com/apis/dashboard).
   Attendre quelques minutes si l'activation vient d'être faite.

**Capture 1 — Ouvrir les API et services activés.**

![Google Cloud : menu APIs and services puis Enabled APIs and services](docs/screenshots/postiz/google-enabled-apis.png)

**Capture 2 — Ouvrir la bibliothèque des API.** Cliquer sur Enable APIs and services et rechercher les trois API YouTube indiquées ci-dessus.

![Google Cloud : bouton Enable APIs and services](docs/screenshots/postiz/google-enable-apis.png)

*Captures de référence issues de la [documentation Postiz](https://docs.postiz.com/self-host/providers/youtube), et non du serveur de recette. Les libellés peuvent évoluer.*

**Retour de recette du 29 décembre 2026 :** sur le serveur de test, Google
avait accepté le compte OAuth mais Postiz ne pouvait pas charger les chaînes.
Le backend recevait un 403 de `youtube.googleapis.com/youtube/v3/channels`
avec `mine=true`, et indiquait que YouTube Data API v3 n'était pas activée
pour le projet OAuth. L'utilisateur a confirmé que la connexion a ensuite
fonctionné ; le retour navigateur contenait `added=youtube` et
`msg=Channel Added`. Activer cette API dans le projet du client OAuth est
donc la correction prioritaire de ce cas, pas une reconstruction Docker.

#### 3. Écran de consentement et utilisateurs tests

Dans [Google Auth Platform – Branding](https://console.cloud.google.com/auth/branding),
renseigner le nom de l'application, une adresse de support, les coordonnées
du développeur et, si demandé, les domaines autorisés et les URL légitimes
de confidentialité/conditions. Utiliser uniquement des domaines que vous
contrôlez.

Dans [Audience](https://console.cloud.google.com/auth/audience), choisir
le type adapté au compte (externe pour Gmail personnel), garder le mode Test
pour la recette et ajouter l'adresse Google propriétaire ou autorisée à
gérer la chaîne dans les utilisateurs tests. Un compte Google Workspace
d'entreprise peut aussi nécessiter une autorisation de son administrateur.

**Capture 3 — Audience et utilisateurs tests.** Le bouton Add users permet d'ajouter le compte Google autorisé. Le menu Data access de la même interface permet de déclarer les portées OAuth demandées.

![Google Auth Platform : Audience, Test users, Add users](docs/screenshots/postiz/google-test-users.png)

Dans [Accès aux données](https://console.cloud.google.com/auth/scopes),
déclarer les portées effectivement demandées par la version Postiz installée.
À titre de référence, les portées recensées pour le fournisseur YouTube
dans [Postiz #1694](https://github.com/gitroomhq/postiz-app/issues/1694) sont :

```text
https://www.googleapis.com/auth/userinfo.profile
https://www.googleapis.com/auth/userinfo.email
https://www.googleapis.com/auth/youtube
https://www.googleapis.com/auth/youtube.force-ssl
https://www.googleapis.com/auth/youtube.readonly
https://www.googleapis.com/auth/youtube.upload
https://www.googleapis.com/auth/youtubepartner
https://www.googleapis.com/auth/yt-analytics.readonly
```

Vérifier celles réellement demandées par l'image utilisée et ne pas ajouter
des droits inutiles. Les scopes du fournisseur peuvent évoluer avec le tag
Postiz. L'utilisateur doit consentir aux droits nécessaires.

En mode Test externe, les autorisations YouTube expirent généralement après
sept jours (refresh token compris). Pour une exploitation autonome durable,
passer à In production lorsque le projet est prêt et satisfaire les exigences
de validation Google applicables. Cela ne garantit ni un jeton permanent ni
le droit de publier une vidéo publique. Vérifier les quotas, restrictions et
règles d'audit YouTube en vigueur avant la mise en production.

Références : [audience et durée des autorisations Google](https://support.google.com/cloud/answer/15549945),
[OAuth Google](https://developers.google.com/identity/protocols/oauth2/web-server),
[quotas et audits YouTube](https://developers.google.com/youtube/data/guides/quota_and_compliance_audits).

#### 4. Client OAuth YouTube

Dans [Google Auth Platform – Clients](https://console.cloud.google.com/auth/clients),
créer un client OAuth de type **Application Web**. Dans les URI de redirection
autorisés, ajouter exactement :

```text
https://postiz.example.com/integrations/social/youtube
```

Remplacer le domaine par celui qui figure dans `POSTIZ_PUBLIC_URL`. Le
schéma, le port éventuel, le domaine et le chemin doivent correspondre
strictement à l'URL réellement utilisée, sans `/api` ni slash terminal.
Google exige HTTPS pour les redirections distantes, sauf l'exception loopback
pour un test local ; avec le tunnel de l'étape 1, l'URI devient
`http://localhost:45678/integrations/social/youtube`.
Ne pas mélanger URL publique et URL localhost dans un même parcours OAuth.

**Capture 4 — URI de redirection du client Web.** Le domaine affiché dans cette capture est un exemple de Postiz : utiliser votre propre URL HTTPS ou localhost via le tunnel.

![Google Cloud : Authorized redirect URIs, chemin integrations social youtube](docs/screenshots/postiz/google-oauth-redirect.png)

Copier le client ID et le secret dans le `.env` local du Studio :

```dotenv
YOUTUBE_CLIENT_ID=VOTRE_CLIENT_ID.apps.googleusercontent.com
YOUTUBE_CLIENT_SECRET=VOTRE_SECRET_OAUTH
```

```bash
chmod 600 .env
docker compose config --quiet
docker compose up -d --no-deps --force-recreate postiz
```

Ne pas remplacer les autres secrets (JWT, PostgreSQL, Temporal), qui sont
générés une fois par le lanceur. Ne jamais pousser `.env`, les secrets
OAuth, les jetons ou les données utilisateurs sur GitHub.

#### 5. Connecter la chaîne dans Postiz

1. Ouvrir Postiz sur son URL configurée et se connecter avec son compte local.
2. Dans les chaînes/intégrations, ajouter YouTube.
3. Sélectionner le compte Google ajouté aux testeurs, puis la chaîne voulue.
   Vérifier préalablement ses droits dans [YouTube Studio](https://studio.youtube.com/).
4. Lire l'écran de consentement Google et autoriser les permissions nécessaires.
5. Après la redirection, vérifier que la chaîne apparaît dans Postiz et
   que le message d'ajout est confirmé.

Pour plusieurs chaînes personnelles ou comptes de marque, répéter l'opération
avec le compte autorisé à gérer chaque chaîne. Si une autorisation ancienne
est incomplète, la révoquer dans
[les connexions tierces Google](https://myaccount.google.com/connections)
puis refaire le parcours depuis une nouvelle session. Cela peut déconnecter
les chaînes déjà associées au même consentement ; vérifier le calendrier
avant toute révocation.

Documentation amont : [configuration de YouTube dans Postiz](https://docs.postiz.com/self-host/providers/youtube).

#### 6. Relier Postiz à la chaîne autonome du Studio

Si l'interface `/autopilot` affiche **Postiz · clé à configurer**, la clé API
Postiz n'a pas encore été chargée par le Studio, même si YouTube est déjà
connecté dans Postiz. Se connecter à Postiz, ouvrir les paramètres
(Settings / API, ou Settings / Developer selon la version), puis copier la
clé API du compte. Ce n'est ni le secret OAuth Google ni une clé YouTube Data
API. Modifier le fichier `.env` existant à la racine du Studio (`nano .env`) ;
ne pas réinitialiser les autres secrets.

**Schéma de configuration (illustration explicative VULNEXIA, pas une capture de l'interface) :**

```mermaid
flowchart LR
  P[Postiz : Settings / API] --> K[Copier la clé API du compte]
  K --> E[".env : POSTIZ_API_KEY"]
  E --> R[Recréer web / worker / autopilot]
  R --> S["Studio : GET /integrations"]
  S -->|Authorization| A["postiz:5000/api/public/v1"]
  A -->|HTTP 200| V[Chaînes disponibles dans le Studio]
```

La clé API est privée : ne jamais l'afficher dans une capture, un ticket ou le README.

```dotenv
POSTIZ_API_URL=http://postiz:5000/api/public/v1
POSTIZ_API_KEY=VOTRE_CLE_API_POSTIZ_PRIVEE
# Facultatif : une clé Google distincte pour les tendances publiques
YOUTUBE_DATA_API_KEY=
```

L'adresse interne reste identique même si le port hôte ou le domaine public
change : `postiz` est le nom DNS du service Compose, `5000` son port HTTP
interne et `45678` le port publié sur l'hôte. Ne pas remplacer l'adresse
interne par l'URL publique du serveur, ni saisir cette URL seule comme une
commande shell. Appliquer la configuration sans reconstruction des images
ni suppression des volumes :

```bash
chmod 600 .env
docker compose up -d --no-deps --force-recreate web worker autopilot
```

Sur une installation déjà mise à jour avec `compose.source.yml`, conserver
les mêmes options `-f docker-compose.yml -f compose.source.yml` pour la
recréation. La commande `bash start.sh up` convient aussi à un démarrage
complet de la stack, mais n'est pas nécessaire pour changer uniquement la clé.

Contrôle non destructif, sans afficher la clé ni envoyer de publication :

```bash
docker compose exec -T web python - <<'PY'
import os
import urllib.request
import urllib.error
url = os.environ["POSTIZ_API_URL"].rstrip("/") + "/integrations"
key = os.environ.get("POSTIZ_API_KEY", "")
if not key:
    raise SystemExit("POSTIZ_API_KEY manquante")
try:
    req = urllib.request.Request(url, headers={"Authorization": key})
    with urllib.request.urlopen(req, timeout=15) as response:
        print("API Postiz : HTTP", response.status)
except urllib.error.HTTPError as error:
    print("API Postiz : HTTP", error.code)
    raise SystemExit(1)
except urllib.error.URLError:
    raise SystemExit("API Postiz inaccessible")
PY
```

Résultat attendu et **validé sur le serveur de recette le 29 décembre 2026** :

```text
API Postiz : HTTP 200
```

Le test confirme la résolution du nom de service interne, la réponse HTTP
et l'authentification de l'API sur `/integrations`, sans publier de vidéo.
Le retour utilisateur confirme que la configuration du Studio fonctionne.
Ce test ne valide pas encore un envoi vidéo ou une publication YouTube.

Un simple `curl` sur l'URL de base `/api/public/v1` (sans endpoint) peut
renvoyer `404 Cannot GET /public/v1` : ce comportement a été observé lors de
la recette et n'indique pas une panne. Utiliser un endpoint existant comme
`/integrations`, avec l'en-tête `Authorization` contenant la clé Postiz.
Pour diagnostiquer un échec du test, un 401/403 oriente vers la clé ou ses
permissions, tandis qu'un 404 sur `/integrations` nécessite de vérifier le
chemin et la configuration du proxy. Un 200 ne garantit pas que la liste
contienne déjà une chaîne ; vérifier la sélection dans l'interface.

Rafraîchir `/autopilot` après la recréation : l'indication de clé manquante
doit disparaître. Ouvrir `/autopilot`, créer les configurations de chaîne, renseigner
l'intégration YouTube appropriée pour chacune, puis tester d'abord en local,
ensuite en brouillon. Une intégration Postiz ne peut être assignée à deux
configurations de publication. Les histoires, préférences, créneaux et
incidents sont isolés par chaîne ; une seule production est active globalement
pour ménager le CPU. Les anciennes préférences sont conservées dans
« Chaîne principale ».

Avant d'activer la publication automatique, vérifier un premier envoi de test
en visibilité privée dans YouTube, ses métadonnées et le calendrier Postiz.
Une connexion réussie à YouTube n'est pas une preuve de publication effective.

#### 7. Diagnostic Postiz / YouTube

Depuis le répertoire du projet, contrôler les URL et la présence des
identifiants sans les divulguer :

```bash
docker compose ps -a
docker compose exec -T postiz printenv \
  MAIN_URL FRONTEND_URL NEXT_PUBLIC_BACKEND_URL BACKEND_INTERNAL_URL NOT_SECURED

docker compose exec -T postiz sh -c '
for v in YOUTUBE_CLIENT_ID YOUTUBE_CLIENT_SECRET; do
    if [ -n "$(printenv "$v")" ]; then
        echo "$v : OK"
    else
        echo "$v : MANQUANT"
    fi
done
'
```

En cas d'échec, suivre les logs pendant une nouvelle tentative :

```bash
docker compose logs -f --since=2m postiz
# Ctrl+C arrête uniquement le suivi des logs, pas le conteneur.
docker compose logs --since=10m postiz 2>&1 |
  grep -Ei 'error|youtube|oauth|scope|invalid|403|401|409|500|504'
```

Masquer les secrets, jetons, cookies, codes OAuth et données personnelles
avant de transmettre des logs. Ne pas publier la sortie complète de
`docker compose config` ou de `printenv`.

| Symptôme | Action |
|---|---|
| `Postiz · clé à configurer` dans le Studio | Récupérer la clé API dans Postiz, renseigner `POSTIZ_API_KEY` dans `.env`, recréer `web worker autopilot` et tester `/integrations`. |
| `404 Cannot GET /public/v1` sur l’URL de base | Tester un endpoint réel avec la clé, par exemple `GET /api/public/v1/integrations` ; voir étape 6. |
| Compte local créé mais connexion impossible | Vérifier les URL, les cookies, le parcours sur le même domaine et le proxy ; pour un test HTTP privé seulement, `POSTIZ_NOT_SECURED=true`. |
| Google 400 `Missing required parameter: client_id` | Renseigner les deux variables OAuth et recréer Postiz ; le login Google de Postiz est une fonctionnalité distincte. |
| Google 403 `access_denied` (application en test) | Ajouter le compte à l'audience des testeurs du bon projet et vérifier les politiques du compte. |
| `redirect_uri_mismatch` | Comparer exactement l'URI OAuth et l'URL Postiz ; HTTPS hors loopback. |
| « Impossible d'ajouter le fournisseur » / chargement des chaînes impossible | Chercher la cause dans les logs ; vérifier en premier YouTube Data API v3 dans le projet OAuth. |
| `Failed to fetch YouTube channels` + API désactivée / HTTP 403 | Activer YouTube Data API v3, attendre la propagation et reconnecter ; aucun rebuild requis. |
| `NotEnoughScopes` | Vérifier les portées effectivement demandées et accordées, renouveler le consentement si nécessaire. |
| `invalid_client` | Contrôler le couple client ID/secret du même client ; s'il est révoqué, créer un secret valide et recréer Postiz. |
| `Invalid state` / `invalid_grant` | Démarrer un nouveau parcours OAuth, contrôler session, cookies, URL et proxy ; ne pas réutiliser un code OAuth. |
| HTTP 409 / 500 / 504 | Lire le backend et les logs proxy à l'heure précise de la tentative ; ne pas supposer que Google est en faute. |
| `POST /api/copilot/chat` en timeout | Incident du Copilot Postiz, distinct du chargement des chaînes ; confirmer la présence de la chaîne. Le Studio utilise Workspace pour sa propre IA. |
| Expiration des autorisations après sept jours | Vérifier si le projet Google est encore en mode Test et renouveler le consentement ou préparer le passage en production. |

Le journal de recette contenait également un timeout Copilot survenu après
l'ajout de YouTube. Ce timeout ne démontre pas à lui seul un échec OAuth ni
une panne de publication. Ne pas activer un moteur IA payant simplement pour
cette erreur.

En cas d'échec de build APT ou de persistance Valkey (`MISCONF`, `No space left
on device`), contrôler le disque avant de diagnostiquer les API :

```bash
df -h /
df -i /
docker system df
docker compose exec -T valkey valkey-cli INFO persistence
```

Si le disque est plein, libérer de l'espace sans supprimer les volumes
des projets. Vérifier notamment `aof_last_write_status:ok` après récupération.
Ne jamais utiliser `docker compose down -v` ni supprimer manuellement
les répertoires Docker/containerd pour dépanner une connexion OAuth.

### Miniatures, SEO et stratégie

Le Studio extrait une image de la vidéo validée, compose une miniature JPEG avec titre (1280×720 ou 720×1280), et demande à Workspace des métadonnées SEO cohérentes avec le texte. Un résultat mal formé produit un aperçu local explicitement identifié ; il ne peut pas être transmis à Postiz. Les miniatures et métadonnées sont consultables dans l'historique, envoyées à Postiz pour les vidéos classiques. Les Shorts ont une miniature locale ; la plateforme peut ne pas accepter de miniature personnalisée via API. L'acceptation de l'image côté YouTube dépend également du compte et de la configuration Postiz. Les métriques de publication sont collectées via /analytics/post/:id périodiquement, avec un budget de 4 requêtes par passage et 6 h entre mesures d'un post. Les vues non disponibles ne sont jamais présentées comme zéro. La stratégie facultative compare les médianes de vues/jour des vidéos âgées de 2 à 14 jours, au moins 2 par format, avec un écart >25% ; en mode « Les deux » elle favorise le format recommandé deux cycles sur trois, conserve un cycle d'exploration, et n'augmente jamais fréquence ou visibilité. Les données ne prouvent pas de causalité.

Les tendances publiques sont facultatives : configurer `YOUTUBE_DATA_API_KEY` (YouTube Data API v3) dans .env pour afficher les listes de vidéos populaires par région. Aucun scraping et aucune copie des vidéos ou de leurs titres. Ce tableau informe l'utilisateur ; l'adaptation automatique repose sur les performances de sa propre chaîne. Aucune garantie de monétisation.

Tests : `python -m unittest discover -s tests -p 'test_*.py'`. La recette réelle Postiz/YouTube nécessite une chaîne et un OAuth configurés ; les tests locaux ne publient rien.


### Diagnostic du manuscrit Autopilot

Si un cycle est « À vérifier » avec `WorkspaceError: workspace_engine` et aucun projet, l'écriture ou la validation éditoriale a échoué avant l'analyse des scènes. Un `Job OK` RQ ne garantit pas une vidéo validée. Depuis la racine du Studio, en l'absence de production en cours :

```bash
docker compose exec -T worker python -u scripts/check_workspace_ai.py --manuscript
docker compose logs --tail=100 worker | grep 'Autopilot manuscript'
```

Ce test synthétique de rédaction et de validation ne lance ni rendu ni envoi Postiz. Les logs et l'historique distinguent `writing`, `review` et `complete`. Le moteur respecte `WORKSPACE_MIN_INTERVAL` entre appels, et `WORKSPACE_ATTEMPTS` est plafonné à deux pour le manuscrit, avec au moins 30 secondes avant l'unique nouvelle tentative d'une erreur moteur confirmée (ou réponse incomplète). Les erreurs d'authentification, de configuration, de limitation et de transport ambigu arrêtent le traitement. Aucun échec éditorial n'est transformé en succès. Le test ne garantit pas la disponibilité permanente de Google AI. Désactiver les cycles récurrents avant de vérifier et clôturer les anciens incidents, puis lancer un nouveau test local.


### Récupérer un test local bloqué sur la fréquence d'image

Le moteur rend les clips à 30 i/s avec une échelle temporelle de 90 kHz et indique leurs durées exactes au concat demuxer. Si FFprobe constate une cadence moyenne ou nominale différente de 30, seul le flux vidéo est normalisé à cadence constante; l'AAC et les chapitres sont conservés. Le contrôle final n'est pas assoupli.

Après mise à jour des sources, mettre les chaînes en pause et attendre la fin des rendus. Pour un test local classique déjà rendu, bloqué spécifiquement sur la fréquence d'image, prendre son identifiant dans l'historique et exécuter :

```bash
docker compose exec -T worker python -u scripts/repair_autopilot_video.py IDENTIFIANT_DU_TEST
````

Ne pas clôturer l'incident avant cette réparation. Le script ne relance ni le manuscrit ni les annotations. Il contrôle de nouveau la résolution, les codecs, la cadence, la durée, le décodage et le niveau sonore; puis crée les métadonnées et la miniature, conserve une copie originale et valide le test **local**. Il ne contacte jamais Postiz et refuse les productions publiques, les incidents non éligibles et les cycles actifs. Si un autre contrôle échoue, l'incident reste ouvert et la vidéo source est préservée.


### Dernière recette : transférer un test local validé vers Postiz

Cette procédure réutilise la vidéo existante, sans relancer l'IA, Piper ni le rendu. Elle ne programme aucune publication YouTube.

1. Mettre les cycles récurrents en pause et attendre la fin des jobs.
2. Sur `/autopilot`, sélectionner la chaîne concernée, choisir **Brouillons Postiz**, la visibilité **Privée**, charger puis sélectionner l'intégration YouTube et cocher **Autoriser les envois à Postiz**. Enregistrer.
3. Vérifier la vidéo, la miniature, les métadonnées et le rapport de validation dans l'historique de production. Cliquer sur **Envoyer en brouillon Postiz** et confirmer.
4. Suivre `docker compose logs -f --tail=100 worker autopilot`. Le serveur recontrôle les annotations, le fichier et la configuration avant le transfert. Le résultat attendu est **Brouillon**, avec un identifiant Postiz.
5. Ouvrir Postiz via le lien de l'interface et vérifier le brouillon, son canal, sa miniature, son titre, sa description et la visibilité privée. Ne publier qu'après cette vérification.

Une erreur avant la création du post peut être retentée explicitement via **Réessayer le brouillon**. Si la création du post a été engagée et que le résultat est incertain, aucun nouvel envoi n'est autorisé depuis ce cycle : vérifier d'abord directement dans Postiz (risque de doublon). Le test local reste distinct d'une publication automatique récurrente. Après validation du brouillon réel, effectuer un nouveau cycle en visibilité privée avant toute activation publique.

Pour mettre à jour uniquement les sources avec les images existantes (si elles correspondent à cette version de la stack), conserver le fichier `.env` et les volumes :

```bash
docker compose -f docker-compose.yml -f compose.source.yml up -d --no-build --no-deps --force-recreate web worker autopilot
```

Ne pas utiliser `down -v` : les projets, comptes et secrets de la stack doivent être conservés.


### Reprendre les annotations Workspace après un incident Autopilot

Un moteur Workspace indisponible (HTTP 502, `workspace_engine`) suspend les appels suivants pour éviter de multiplier les requêtes. Les scènes non sollicitées sont distinguées par `workspace_suspended`. Les annotations locales ne sont jamais considérées comme validées par l'IA.

Si le manuscrit existe et que les annotations Workspace sont incomplètes, **ne pas clôturer l'incident et ne pas relancer un nouveau test local**. Mettre toutes les chaînes en pause, attendre les jobs actifs, puis vérifier le moteur avec `docker compose exec -T worker python -u scripts/check_workspace_ai.py --raw`. Après rétablissement du moteur, ouvrir l'historique Autopilot et cliquer sur **Reprendre les annotations IA**.

La reprise conserve le même identifiant de cycle, le manuscrit et les scènes Workspace validées. Elle contrôle l'intégrité du manuscrit, réserve le projet et relance uniquement les scènes issues des règles locales. Si l'IA échoue de nouveau, le cycle reste à vérifier et les résultats obtenus sont conservés. Une fois toutes les scènes validées, le rendu et les contrôles reprennent. Ce cycle de récupération reste strictement local, même si sa configuration d'origine autorisait une publication. Le transfert privé en brouillon reste une étape séparée.

En terminal, alternative au bouton (remplacer l'identifiant) :

```bash
docker compose exec -T worker python -c 'from app.autopilot import reserve_resume; print(reserve_resume("IDENTIFIANT_DU_CYCLE")["id"])'
```

Ne pas cliquer sur les deux commandes de reprise. Aucun changement de quota, de timeout ou de certificat n'est nécessaire pour cette fonctionnalité. 


### Workspace : diagnostic du sélecteur Google et reprise persistante

Workspace reste le seul directeur artistique accepté en production autonome. Aucun remplacement par un autre modèle ni tentative de contournement d'un refus d'accès.

Le CLI utilise par défaut `.pWvJNd` et le sélecteur de fin associé à sa version épinglée. Une page qui ne contient pas ce conteneur peut être une page de résultats classique, une interface modifiée ou une page d'accès refusé. Ne jamais utiliser `body`, `main` ni un conteneur de résultats comme réponse IA. Aucun sélecteur alternatif n'est inventé automatiquement.

Le script `prepare_workspace.sh` applique maintenant un patch vérifié au **contexte de build local uniquement** ; le checkout privé Workspace n'est pas modifié. Une version incompatible du patch CLI ou de l'engine arrête la préparation avant le remplacement du contexte. Dans la stack existante, attendre la fin de tous les jobs et mettre toutes les chaînes en pause avant cette mise à jour ciblée :

```bash
bash scripts/prepare_workspace.sh
docker compose build workspace
docker compose up -d --no-build --no-deps --force-recreate --wait workspace
docker compose -f docker-compose.yml -f compose.source.yml up -d --no-build --no-deps --force-recreate web worker autopilot
docker compose exec -T worker python -u scripts/check_workspace_ai.py --raw
docker compose logs --since=10m workspace 2>&1 | grep -E 'Workspace diagnostic|POST /api/v1/ask'
```

Le test `--raw` utilise uniquement un passage de fiction de test. L'endpoint santé ne teste pas le moteur réel. Les logs structurés contiennent le statut HTTP, les nombres de conteneurs et quelques noms de classes de régions sémantiques ; ils ne contiennent ni le texte de la page, ni les prompts, ni les URL complètes, ni les cookies. Les classes candidates sont des indices, pas des réponses IA confirmées.

- `workspace_selector` : conteneur absent, ambigu, ou sélecteur invalide ; intervention requise. Après avoir **vérifié** les sélecteurs uniques de la réponse IA et de son marqueur de fin sur la page réelle, définir `WORKSPACE_ANSWER_SELECTOR` et éventuellement `WORKSPACE_FOOTER_SELECTOR` dans `.env` et recréer seulement le service Workspace. Laisser vides pour les sélecteurs amont. Puis retester. Ne pas élargir vers les résultats de recherche.
- `workspace_access` : accès refusé ou interaction requise ; respecter la décision du service, ne pas multiplier les requêtes.
- `workspace_engine_http` : erreur HTTP Google ; examiner le statut et les logs avant une reprise.
- `workspace_response_missing` : réponse absente sur la page Google AI Mode attendue (HTTP 200, aucun refus détecté, aucun conteneur de réponse ou de fin, absence de résultats de recherche et région principale présente). C'est une absence potentiellement temporaire, pas une preuve que le sélecteur est correct ; éligible à une reprise bornée. Aucun sélecteur alternatif n'est choisi automatiquement.
- `workspace_engine_timeout` et `workspace_unreachable` : autres erreurs temporaires identifiées, également éligibles à une reprise différée automatique.

Chaque scène traitée est persistée dans SQLite avant la suivante, avec le rapport d'annotations. Les scènes en attente ou issues des règles locales ne peuvent jamais valider une vidéo autonome. Une reprise explicite peut également rouvrir un incident clôturé sans fichier vidéo ni publication, après contrôle du projet. Elle nécessite un worker autonome libre (aucun cycle actif), mais n'exige plus de mettre les chaînes en pause ; elle n'envoie rien à Postiz.

Les cycles récurrents actifs en configuration inchangée, les prévisualisations et les reprises manuelles peuvent reprendre automatiquement uniquement les annotations manquantes après un délai d'au moins 15 minutes, au maximum trois reprises (15, 30, puis 60 minutes par défaut). Variables : `WORKSPACE_AUTO_RESUME_ATTEMPTS=3` (0 pour désactiver ; les valeurs existantes dans `.env` sont conservées), `WORKSPACE_AUTO_RESUME_MINUTES=15`. Une prévisualisation ou la continuation d'une reprise manuelle reste strictement locale, même si la chaîne est réactivée. L'historique affiche « Reprise automatique prévue », la date de la prochaine tentative et le compteur. Une fois le budget épuisé, une vérification est nécessaire. Un cycle clôturé, un refus d'accès, une erreur ambiguë, une erreur éditoriale ou un sélecteur invalide ne redémarrent pas automatiquement ; les cycles récurrents en pause ne reprennent pas non plus. Les incidents d'accès ou de configuration du moteur partagé bloquent les requêtes. Les erreurs temporaires d'une scène (JSON invalide, champs invalides, réponse incomplète ou timeout) permettent à l'autre chaîne de travailler pendant le délai de reprise. Après épuisement des reprises, un incident sans publication est isolé et les prochains créneaux peuvent reprendre. Après une reprise automatique réussie, les contrôles éditoriaux et techniques et la configuration active de publication restent obligatoires ; un transfert dont le résultat est incertain n'est jamais rejoué.

Après mise à jour, les anciens incidents `workspace_selector` ne sont pas automatiquement reclassés : leurs diagnostics ne contiennent pas le nouvel indicateur de page. Vérifier l'erreur actuelle et effectuer une reprise explicite unique d'un ancien incident d'annotation, sans artefact ni transfert ; si une nouvelle absence de réponse est détectée comme temporaire, le planificateur la prendra ensuite en charge. La reconstruction du service Workspace est nécessaire pour activer le diagnostic enrichi, puis recréer web, worker et autopilot avec le code mis à jour. Ne supprimer aucun volume et ne pas écraser `.env`.

La recette réelle du sélecteur sur le serveur reste nécessaire : les tests hors ligne vérifient le patch et la reprise, pas la disponibilité actuelle de Google AI Mode.


### Moteur texte local derrière Workspace : Ollama + Qwen 2.5 7B

Le Studio reste en `LLM_PROVIDER=workspace` : l'API HTTPS authentifiée, ses certificats, les conversations et les contrôles éditoriaux ne changent pas. Workspace choisit explicitement son moteur via `WORKSPACE_ENGINE`. Aucun retour automatique vers Google n'est effectué si Ollama est indisponible. Le modèle ne crée ni image, ni audio, ni vidéo ; Piper, le moteur graphique et FFmpeg gardent leurs rôles.

Configuration conseillée pour un serveur CPU avec environ 32 Gio de RAM et au moins 12 Gio de disque libre avant le téléchargement (marge pour l'image et le modèle) :

```dotenv
LLM_PROVIDER=workspace
INSTALL_GOOGLE_AI=0
WORKSPACE_ENGINE=ollama
COMPOSE_PROFILES=workspace-local
WORKSPACE_OLLAMA_MODEL=qwen2.5:7b
WORKSPACE_OLLAMA_THREADS=4
WORKSPACE_OLLAMA_CPUS=4
WORKSPACE_OLLAMA_MEMORY=10g
WORKSPACE_OLLAMA_TIMEOUT=600
WORKSPACE_TIMEOUT=700
```

Ne pas écraser le fichier `.env` existant, ni dupliquer les variables ; ajouter le profil à une liste `COMPOSE_PROFILES` existante si nécessaire. Le modèle quantifié occupe environ 4,7 Go sur disque (hors image et cache). Le service a une limite de 10 Gio, une seule requête active, un contexte de 8192 tokens et aucun port publié. La limite n'est pas une garantie de performance : mesurer CPU, RAM et temps de génération sur le serveur. L'ancien service Ollama du profil `llm` n'est pas requis et ne doit pas être démarré pour cette intégration. Le réseau dédié permet le téléchargement initial, puis les inférences ne nécessitent plus Internet.

Migration d'une installation existante : mettre toutes les chaînes en pause, attendre la fin de chaque traitement, sauvegarder `.env` et récupérer les sources mises à jour sans supprimer de volumes. Exécuter :

```bash
bash start.sh local-ai
docker compose exec -T worker python -u scripts/check_workspace_ai.py --health-only --expect-engine ollama
docker compose exec -T worker python -u scripts/check_workspace_ai.py --manuscript --expect-engine ollama
docker compose exec -T worker python -u scripts/check_workspace_ai.py --multi --expect-engine ollama
docker stats --no-stream $(docker compose ps -q workspace-ollama)
```

Le téléchargement se fait une fois via `ollama pull` si le modèle est absent ; `workspace-ollama-models` préserve les poids. Le lancement vérifie l'absence de campagne active et de jobs RQ avant le redémarrage ciblé. Le diagnostic santé confirme le backend configuré, pas l'inférence. Les tests de manuscrit et d'annotations sont synthétiques, sans publication. En cas d'échec, consulter les logs de Workspace et de workspace-ollama ; ne pas réactiver les campagnes avant validation d'une prévisualisation complète. Une ancienne erreur Google n'est pas automatiquement rejouée : clôturer explicitement l'incident après vérification, puis lancer un nouveau test local.

Les commandes `start.sh up` et `start.sh upgrade` préparent aussi le modèle lorsque le moteur local est sélectionné. Pour revenir au moteur précédent, remettre `WORKSPACE_ENGINE=google_ai` et retirer le profil `workspace-local` de la liste, puis recréer Workspace après avoir arrêté les cycles. Arrêter explicitement `docker compose --profile workspace-local stop workspace-ollama` si le service n'est plus utilisé. Ne supprimer aucun volume.

### Contrôle éditorial avant export et publication

Le manuscrit Autopilot est vérifié localement avant la validation Workspace, puis avant le rendu et tout transfert Postiz. Les commentaires de type « Si vous souhaitez orienter la suite », listes Markdown, liens et répétitions exactes de paragraphes substantiels sont détectés : une réécriture bornée est tentée lors de la rédaction, sinon le cycle est bloqué. Le texte n'est pas tronqué ni modifié silencieusement. Les règles sont conservatrices et ne remplacent pas une écoute humaine.

Le SEO demande trois champs étiquetés ou un JSON strict : titre narratif, description et mots-clés. Le brief éditorial n'est plus utilisé comme titre de secours. Une réponse invalide fournit uniquement un aperçu local (`seo.source=local`), interdit à l'envoi vers Postiz. Les anciens rendus sont revérifiés avant tout brouillon, y compris les manuscrits et titres déjà enregistrés. Pour un manuscrit contaminé, conserver le rendu comme test technique et lancer un nouveau test local ; ne pas corriger seulement le titre d'une vidéo dont la narration contient encore des interventions du modèle. La recette réelle Workspace/Postiz reste nécessaire.

La barrière éditoriale couvre également les offres de suite anglaises (« Sharing … would let me write a follow-up scene ») et le Markdown en ligne. Un SEO doit désormais avoir explicitement `source=workspace` et 5 à 12 mots-clés valides, y compris pour un ancien rendu : l'absence de provenance n'est pas assimilée à une validation. Les fichiers existants restent consultables ; un ancien rendu contaminé doit être régénéré, jamais publié en corrigeant seulement sa description.

### Séparation du brief éditorial et du contenu publié

Le champ « Thème des histoires originales » reste une instruction interne de rédaction, pas un titre ni un texte à inscrire sur les illustrations. Le SEO Workspace est demandé à partir de la narration seulement (sans brief, date, nom de chaîne ni titre de travail), avant le rendu. Le titre narratif validé est utilisé dans le projet, les métadonnées MP4, la miniature et Postiz. Les Shorts reçoivent leur propre titre et ne recopient pas les métadonnées de la source. Des contrôles conservateurs bloquent les fragments recopiés du brief et ses en-têtes dans les titres ; les mots génériques de genre peuvent être communs au récit. Le titre et le SEO ne sont pas inventés en secours pour publier : s'ils restent invalides, le manuscrit et les annotations validées sont conservés sans commencer le rendu, et une reprise manuelle est possible. Les illustrations reçoivent les prompts des scènes et une consigne d'absence de texte/logo, pas le brief. Le moteur procédural ne dessine aucun texte ; un backend graphique externe peut toutefois ne pas suivre la consigne et doit être vérifié visuellement. La miniature affiche seulement le titre narratif. Les anciens rendus ne sont pas réécrits.

### Autopilot : budget de narration et contrôle de durée

Le moteur Workspace (y compris Qwen 2.5 7B via Ollama) rédige une histoire selon un premier budget de 150 mots/minute. Les parties de production visent au maximum 150 mots chacune ; par exemple un budget recalibré à 182 mots est réparti en deux parties de 91 mots. La plage 88–112 % est une préférence, non un motif de rejet : la durée audio mesurée tranche. Les bornes de sécurité par partie restent obligatoires (50–180 % de la cible, 12 à 300 mots selon la cible, maximum 3450 caractères et 12 scènes). Une réécriture au maximum par partie est demandée en cas de dépassement des bornes de sécurité ou d'anomalie éditoriale ; un texte toujours hors limites est bloqué avant annotation. Les diagnostics enregistrent les mots, les caractères et les scènes en cas de rejet. Les validations éditoriales et techniques restent obligatoires.

Après annotation Workspace, Piper produit les WAV ; la durée réelle est mesurée avant les illustrations et le rendu MP4. Un ajustement de tempo FFmpeg limité normalement à ×0,85–×1,20 préserve la hauteur de voix, le texte et les fichiers audio originaux ; les sous-titres sont resynchronisés. Si une narration légèrement trop longue dépasse encore la fenêtre de durée, une accélération exceptionnelle jusqu'à ×1,25 est autorisée avant toute nouvelle rédaction : par exemple, une narration de 91,247 s pour une cible de 60 s peut atteindre environ 73 s, dans la fenêtre inchangée de 45–75 s. Ce mécanisme ne garantit pas exactement 60 s et ne modifie ni les seuils finaux ni la limite des Shorts. Si la durée reste hors tolérance, le cycle recalcule le budget de mots par `nombre_de_mots × durée_cible / durée_audio_mesurée` (borné pour limiter la charge). Workspace rédige et valide un nouveau manuscrit, puis les scènes sont réannotées et mesurées. Deux révisions de durée maximum par cycle, y compris après une reprise : les anciens projets et leurs diagnostics sont conservés. Une erreur IA ou TTS n'est pas assimilée à une simple erreur de durée.

Le contrôle final FFprobe conserve ses seuils (±25 %, minimum ±10 s, limite Short). L'historique affiche la durée brute, la durée prévue et le facteur de tempo (`duration_report`), le nombre de réécritures (`duration_revisions`) et les mesures précédentes (`duration_attempts`). Les mesures du même projet ne sont pas dupliquées lors d'une reprise. Après épuisement du budget, la production reste en incident : ni rendu non conforme ni publication forcée.

Pour reprendre un ancien incident de durée sans fichier vidéo ni publication, attendre que le worker autonome soit libre et utiliser **Reprendre la production** (ou `reserve_resume`), la reprise manuelle reste locale. Une ancienne vidéo de 118,9 s demandée pour 60 s ne doit pas être forcée à ×2 ni déclarée validée : conserver le fichier, clôturer l'incident local sans publication puis lancer un nouveau test. Les cycles restent soumis à la validation éditoriale, aux annotations Workspace complètes, au contrôle technique et aux vérifications Postiz.

### Planification sur sept jours et histoires fournies

Dans **Chaînes autonomes**, choisir **7 jours glissants à préparer en avance**,
la fréquence quotidienne, l'heure de départ et le fuseau. Le calendrier montre
les créneaux des sept dates locales (aujourd'hui et les six suivantes). Le worker
prépare un seul rendu à la fois, réserve les créneaux durablement et évite les
doublons. Les créneaux trop proches ou passés ne sont pas rattrapés en rafale.
Pour publier réellement, sélectionner Programmation automatique, la chaîne
Postiz, la visibilité souhaitée, autoriser les envois et activer les cycles.
Les réglages existants ne sont pas activés par la mise à jour.

Dans **Mes histoires à programmer**, ajouter un sujet interne et coller le texte
narratif brut (original ou autorisé). En mode mixte, les histoires en file sont
prioritaires sur les scripts IA ; en mode « Uniquement mes histoires », la
production attend si la file est vide (sauf extrait dérivé d'une vidéo déjà créée).
Une histoire en cours ne peut plus être retirée ; les incidents restent visibles.
Le texte n'est pas réécrit pour atteindre une durée arbitraire : la durée réelle
de la narration est utilisée (maximum 30 min en classique, 60 s en Short).
La validation éditoriale, les annotations Workspace et les contrôles techniques
restent obligatoires. Le sujet est un repère interne, non injecté dans la vidéo.
Les histoires déjà réservées ne sont pas automatiquement rejouées.

Le mixage v4 plafonne l'ambiance à 12 % du niveau RMS de la voix active
(environ -18,4 dB), y compris pour les annotations anciennes et les aperçus.
Les vidéos déjà rendues ne sont pas modifiées ; un nouveau rendu est nécessaire.


### Métadonnées SEO centrées sur le récit

Le titre, la description et les mots-clés ne décrivent que l'histoire, ses
personnages, son genre et son ambiance. Aucune signature automatique sur les
outils de production n'est ajoutée. Les mentions du procédé de production
détectées dans les trois champs déclenchent une correction IA bornée ; si la
correction échoue, le SEO de secours reste exclusivement local et la publication
est bloquée. Les mentions légales et les réglages de déclaration de contenu
synthétique propres à YouTube restent indépendants et ne sont pas désactivés
(`made_with_ai` reste inchangé dans Postiz).

Pour les productions existantes non encore transmises, la reprise ou l'envoi
manuel retire uniquement l'ancien pied de description exact ajouté par le
Studio. Aucune publication ou brouillon déjà transmis à Postiz n'est modifié
automatiquement.

## Deuxième instance Postiz : identifiants OAuth indépendants

Le Studio accepte deux instances de publication indépendantes. Les campagnes
existantes restent sur `primary` (port 45678) sans migration destructive.
La deuxième instance (`secondary`, port 45679) possède ses propres secrets,
son compte Postiz, son PostgreSQL, son Redis, son Temporal et ses volumes.
Le seul réseau commun est `vulnexia-audiobook_default`, sur lequel le frontend/API
secondaire apparaît sous le nom unique `postiz-secondary`. Les bases ne sont
pas sur ce réseau partagé. Les rendus continuent dans la file CPU existante,
un à la fois. Les statistiques suivent l'instance enregistrée dans le cycle.

**Ne jamais lancer `compose.postiz-secondary.yml` comme overlay du premier
Compose. Ne jamais utiliser `down -v` pour tenter une mise à jour.**

### Installation en deux étapes

1. Renouveler tout secret OAuth déjà communiqué. Dans le projet Google Cloud
   secondaire, activer YouTube Data API v3, configurer les utilisateurs test
   et le client Web. URI de redirection :
   `<URL publique secondaire>/integrations/social/youtube`.
   Préférer une URL HTTPS distincte via reverse proxy vers 127.0.0.1:45679.
   Le HTTP direct au port 45679 est réservé aux essais sur réseau de confiance.
2. Exécuter depuis le répertoire du Studio :

   ```bash
   python3 scripts/configure_postiz_secondary.py init
   ```

   Le script demande les nouveaux identifiants sans écho, génère des secrets
   propres à l'instance et réutilise l'image Postiz locale de la première
   instance. Aucun redémarrage de la première stack. Il écrit le fichier
   `.env.postiz-secondary` avec permissions 0600. Prévoir des ressources et
   de l'espace disque pour une deuxième base et les futures vidéos.
3. Dans Postiz secondaire, créer le compte local, connecter la deuxième chaîne
   YouTube et obtenir sa clé Public API. Fermer ensuite les inscriptions :

   ```bash
   python3 scripts/configure_postiz_secondary.py lock
   python3 scripts/configure_postiz_secondary.py link
   ```

   La commande link vérifie l'API secondaire et au moins une chaîne YouTube
   active ; elle ajoute seulement les variables POSTIZ_SECONDARY_* à .env
   après sauvegarde. Aucun redémarrage de Studio n'est automatique. Ne jamais
   utiliser la clé Google à cet endroit.

4. Une fois les sources de mise à jour présentes, **attendre la fin de tout
   traitement**, arrêter le planificateur et empêcher de nouvelles demandes GUI
   avant de recréer web, worker et autopilot avec l'overlay source. Ne pas
   redémarrer les services Postiz/Temporal existants. Reprendre le planificateur
   après vérification. La commande habituelle de mise à jour source est :

   ```bash
   docker compose -f docker-compose.yml -f compose.source.yml up -d \
     --no-build --no-deps --force-recreate web worker autopilot
   ```

5. Dans /autopilot : Nouvelle chaîne, choisir Postiz secondaire, Charger,
   sélectionner l'identifiant YouTube, enregistrer en pause et mode local.
   Vérifier un rendu puis un brouillon privé avant d'activer les publications.
   Changer d'instance dans le formulaire efface l'ancien identifiant YouTube
   et retire l'autorisation de publication.

Vérification en CLI :

```bash
python3 scripts/configure_postiz_secondary.py status
docker compose exec -T worker python - <<'PYTHON'
from app.postiz import Postiz
for instance in ("primary", "secondary"):
    print(instance, [(x["id"], x.get("name")) for x in Postiz(instance).integrations()
                     if x.get("identifier")=="youtube" and not x.get("disabled")])
PYTHON
```

Les anciennes données ne contenant pas de champ `postiz_instance` sont
interprétées comme appartenant à l'instance principale. Les identifiants de
chaîne ne sont uniques qu'au sein d'une instance. Une clé secondaire absente
ou une intégration indisponible bloque la publication au lieu de basculer vers
le premier Postiz. Les jetons Google en mode test peuvent expirer au bout de
sept jours : planifier la mise en production OAuth conformément aux exigences
Google. Une seconde instance n'est pas une manière de contourner les limites
ou les règles des API YouTube.

Les installations utilisant exactement la version hebdomadaire
`c805cfbcdc5b0c1d9f7346c096fb1580f75e2249` peuvent utiliser le script
d'activation sûr depuis la **nouvelle archive extraite séparément** :

```bash
python3 /chemin/archive-extraite/scripts/activate_postiz_secondary.py /chemin/studio-installe
```

Le script compare les fichiers locaux à la version attendue, refuse les
modifications locales inconnues, suspend le planificateur et vérifie les
registres RQ et les états SQLite avant de stopper le worker. Il restaure
les services antérieurs si un traitement est actif. Les fichiers sources
sont sauvegardés avant copie. Aucune base, vidéo ou configuration OAuth
primaire n'est remplacée. Pour configurer l'instance secondaire avant
l'activation des nouvelles sources, copier uniquement
`compose.postiz-secondary.yml` et `scripts/configure_postiz_secondary.py`
depuis l'archive dans l'installation en cours.


### Production continue 24 h/24, 7 j/7

Activer chaque chaîne, choisir la planification à 7 jours, conserver les horaires
de publication voulus et laisser le service `autopilot` démarré. Le calendrier est
glissant ; le worker partagé produit un cycle à la fois, de jour comme de nuit.
Les réservations existantes sont conservées et les créneaux passés ne sont pas
rejoués en rafale. Les incidents isolés restent visibles et ne valent jamais
validation. Une erreur de scène récupérable déclenche jusqu'à trois reprises
différées ; une panne temporaire du moteur partagé entraîne une attente commune
et, après épuisement, un refroidissement de deux heures. Un refus d'accès ou une
configuration moteur invalide exige une correction. Une publication incertaine
bloque sa chaîne sans renvoyer le post. La cadence configurée est un objectif,
pas une garantie de débit CPU ou de disponibilité de YouTube.

Depuis une archive de cette version extraite dans un autre dossier, lancer
`python3 scripts/activate_continuous_scheduler.py /chemin/studio`. Le script
arrête uniquement la réservation de nouveaux cycles, attend jusqu'à trois heures
la fin des travaux déjà réservés et vérifie de nouveau le worker avant de modifier
les sources. Les services Postiz et les volumes restent intacts. Le script
redémarre le planificateur s'il tournait avant l'opération ; sinon le démarrer
explicitement avec `docker compose start autopilot`. Ne pas modifier les fichiers
sources pendant le rendu d'un cycle.

### Découverte YouTube et espace disque (deux instances Postiz)

La viralité n'est jamais garantie. Le pipeline améliore la découverte organique :
accroche narrative dès les deux premières phrases (sans interrompre le récit),
titre spécifique et attractif sans fausse promesse, synopsis sans révéler la fin,
5 à 12 mots-clés distincts et budget total de 500 caractères conforme à YouTube.
Postiz ajoute au maximum trois hashtags directement dérivés des mots-clés
validés, à la fin de la description ; aucun hashtag générique de viralité ni
tendance hors sujet. Le champ SEO reste sans mention de la méthode de création ;
le signalement de contenu synthétique propre à YouTube reste inchangé.
La miniature choisit la meilleure lisibilité parmi trois images du propre rendu
(contraste/luminosité), sans recourir à des images externes. Le suivi des vues,
likes et commentaires et la recommandation de format comparative restent
indépendants pour les deux chaînes ; aucun achat de vues ou faux engagement.

Références : [titres, descriptions et tags](https://support.google.com/youtube/answer/146402),
[hashtags](https://support.google.com/youtube/answer/6390658),
[optimisation de découverte](https://support.google.com/youtube/answer/141805).

#### Confirmation et nettoyage automatiques

La programmation n'est pas une publication. Le planificateur contrôle
périodiquement les posts de l'instance Postiz d'origine à partir de leur ID et
date prévue. Il exige un statut `PUBLISHED`, la bonne intégration YouTube,
absence d'erreur, une URL vidéo YouTube valide, puis consulte indépendamment
l'API officielle YouTube Data v3 : vidéo exacte, titre identique, traitement
`processed`, visibilité publique/non répertoriée conforme. En cas d'absence
de données, authentification impossible, quota, erreur ou résultat contradictoire,
il ne supprime rien. Deux contrôles positifs espacés d'au moins 15 minutes et
un délai d'au moins 24h après la publication sont exigés. L'interface affiche
la confirmation, le lien YouTube et le nombre de Mio libérés.

Le nettoyage concerne les nouveaux rendus autonomes pour lesquels le studio a
enregistré avant le transfert la liste et les empreintes des fichiers MP4
(taille, mtime nanoseconde, inode, périphérique). Il supprime uniquement les
MP4 générés correspondants dans `/data/projects/<id>/output/` (vidéo finale
et clips intermédiaires). Le projet ne doit pas être en cours de traitement,
les fichiers ne doivent pas avoir changé, ni être des liens symboliques.
Les manuscrits, métadonnées, miniatures, sous-titres, statistiques et preuves
de publication sont conservés. Les anciens rendus sans manifeste, brouillons,
vidéos privées, aperçus locaux, projets partagés avec des Shorts dérivés,
sauvegardes et copies dans les volumes Postiz ne sont pas supprimés. Les caches
audio/images ne sont pas concernés. Aucun appel de suppression à YouTube/Postiz.

1. Activer YouTube Data API v3 dans Google Cloud et créer une **clé API** (pas
   le Client ID ni le secret OAuth). Limiter sa portée à YouTube Data API v3,
   avec restriction IP serveur si applicable. La clé permet de vérifier les
   vidéos publiques des deux chaînes ; une deuxième clé est facultative.
2. Sur le serveur, configurer la clé sans l'afficher :
   `python3 scripts/configure_youtube_cleanup.py`. Le script préserve .env,
   sauvegarde ses anciennes valeurs en mode 600 et recrée uniquement autopilot.
   Utiliser `PUBLISHED_VIDEO_CLEANUP=0` pour observer les preuves sans supprimer.
3. Vérifier `docker compose logs --since=30m autopilot` et dans le GUI
   « Publiée · confirmée ». Après le délai de sécurité, « Vidéos locales
   supprimées ». Une clé absente affiche le statut correspondant et interdit
   la suppression par le vérificateur intégré. Un contrôle complémentaire sans
   clé, moins probant, est décrit dans le [guide d’exploitation](docs/EXPLOITATION.md).

Mise à jour d'une installation déjà sur le correctif continu (154a36e) :
extraire l'archive de la nouvelle version séparément puis exécuter depuis
l'archive `python3 scripts/activate_youtube_lifecycle.py /chemin/studio`.
L'installateur attend les jobs actifs, préserve les volumes, .env et les deux
Postiz. Tester la première publication réelle et la suppression d'un rendu
de test sur le serveur avant de considérer la recette en production terminée.
Documentation API : [Postiz list posts](https://docs.postiz.com/public-api/posts/list)
et [YouTube video status](https://developers.google.com/youtube/data/reference/rest/v3/videos).


## Guide d’exploitation

Voir [Exploitation, chaînes supplémentaires, maintenance et sauvegardes](docs/EXPLOITATION.md).
