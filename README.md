# VULNEXIA Audiobook Studio

**Anticiper. Détecter. Protéger. — VULNEXIA**  
Studio indépendant pour créer des livres audio illustrés en vidéo YouTube. GPL-3.0, auto-hébergé, sans GPU et sans API payante obligatoire.

## Démarrage

Prérequis : Linux amd64 recommandé, Docker Engine avec Compose v2, connexion Internet au premier build et téléchargement des modèles. Aucun périphérique GPU ni CUDA.

```bash
git clone https://github.com/Cy6er-Guy/vulnexia-audiobook-studio.git
cd vulnexia-audiobook-studio
cp .env.example .env
docker compose up -d --build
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
  W --> L[Rules / Ollama]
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
    llm.py                découpage, règles, Ollama
    tts.py                Piper, eSpeak, commande locale, modulation
    image.py              illustrations originales, assets, commande locale
    video.py              clips, sous-titres, loudnorm, MP4
  static/                 interface studio
scripts/worker.sh         modèles puis worker
tests/                    tests unitaires, média et HTTP E2E
docker-compose.yml
.env.example
```

## Providers

### Voix et émotions

Piper 1.9.0 utilise ONNX Runtime CPU. Français SIWIS, anglais LJ Speech, arabe jordanien Kareem medium. Au premier démarrage le worker télécharge les modèles si absents. Préinstaller les fichiers .onnx et .onnx.json dans le volume voices si le serveur est hors ligne. La voix ar_JO-kareem-medium est installée automatiquement, même si PIPER_VOICE_AR n’est pas spécifiée ; aucune bascule silencieuse vers eSpeak en mode Piper. Une deuxième voix Piper par langue est configurable avec PIPER_CHARACTER_FR/EN/AR. Aucun clonage vocal.

Le panneau **Catalogue de voix** charge l’index officiel [voices.json](https://huggingface.co/rhasspy/piper-voices/blob/main/voices.json), avec cache local de 24 h et repli hors ligne. Filtre langue, recherche, taille estimée, état installé, installation asynchrone RQ et suivi. Les modèles et fichiers de configuration sont téléchargés dans un répertoire temporaire, puis déplacés atomiquement dans /models. Aucun wget nécessaire. La file d’installation partage le worker : si un rendu est actif, attendre son tour. Chaque scène possède un menu des voix installées ; « Appliquer la voix au personnage » affecte toutes les scènes portant le même nom. La sélection individuelle peut ensuite être modifiée. Changer de voix ou de prosodie invalide le cache narration, changer d'ambiance ne le fait pas. Un ancien projet sans ces champs reste compatible. Vérifier la licence de chaque voix avant usage commercial.

Les sept émotions sont neutre, heureux, nerveux, triste, en_colere, tendu, sarcastique. Une modulation post-TTS agit sur la vitesse, le pitch (indépendamment du débit), l'EQ et les silences ; l'intensité interpole les réglages. Les profils v3 séparent davantage les émotions (pitch jusqu’à ±4,5 demi-tons, vitesses 0,72–1,34 avant intensité, pauses jusqu’à 0,85 s, EQ présence jusqu’à +9 dB), avec une variation de contour par réplique. Les règles locales ajustent désormais l’intensité selon l’émotion, les répétitions, les termes emphatiques et la ponctuation. Un bouton « Recalibrer intensités » recalcule intensité et débit des scènes existantes sans changer leurs textes, voix ni émotions. Ce traitement reste une modulation post-TTS, pas un modèle neuronal émotionnel natif. Les répliques sont découpées en unités de 35 mots au maximum ; les timestamps proviennent de la durée réelle du PCM, pas d'un alignement phonème à phonème.

`TTS_PROVIDER=espeak` permet un mode rapide sans modèles, moins naturel. `TTS_PROVIDER=command` exécute un wrapper local administrateur : `TTS_COMMAND=/opt/tts-wrapper --text {text_file} --output {output} --emotion {emotion} --language {language} --speaker {speaker}`. Le wrapper doit écrire un WAV. Un moteur expressif CPU (Bark, StyleTTS2, XTTS si licence appropriée) peut être installé séparément ; aucune intégration native, aucun modèle lourd inclus. Ne pas utiliser XTTS pour une exploitation commerciale sans vérifier sa licence.

### Illustrations

Le mode procédural génère de nouvelles compositions vectorielles raster originales (relief, ciel, forêt, silhouettes urbaines, palette émotionnelle), semées par scène/prompt/révision. Ce ne sont pas des images diffusion photoréalistes et la compréhension visuelle est limitée à des règles simples. Aucun réseau ni asset tiers nécessaire.

`IMAGE_PROVIDER=assets` choisit des images dans /data/assets par mots-clés du nom de fichier, sinon repli procédural. Fournir uniquement des images libres ou autorisées. Exemple : `docker compose cp ./assets worker:/data/assets`.

`IMAGE_PROVIDER=command` permet de brancher un wrapper CPU local, par exemple stable-diffusion.cpp compilé sans CUDA :
`IMAGE_COMMAND=/opt/sd-wrapper --prompt {prompt} --output {output} --seed {seed}`.
Ce wrapper est à installer et monter par l'administrateur (Compose override) ; il doit écrire un PNG. Résolution suggérée 512×512 ou 768×448 et upscaling simple. Le mode diffusion n'est pas installé par défaut. Les poids peuvent avoir des restrictions différentes du logiciel.

### Ambiances sonores locales

Huit ambiances non musicales : atmosphère de pièce, pluie, orage lointain, forêt nocturne, feu, vent du désert, souffle sombre, pas stylisés. « Automatique » choisit une ambiance selon le texte et l’émotion, « Silence volontaire » désactive le son. Gemini peut aussi décider d'un silence intentionnel. Les sons originaux sont générés localement à partir de bruit filtré (FFmpeg) et restent stylisés, pas des enregistrements réalistes. Les fichiers générés v3 résident dans /data/assets/ambience/.generated-v3 ; un WAV dans /data/assets/ambience portant le même nom est utilisé en priorité afin de préserver les fichiers personnels existants. Noms : room_tone.wav, rain.wav, thunder.wav, night_forest.wav, fireplace.wav, desert_wind.wav, suspense.wav, footsteps.wav. Remplacer par un fichier dûment licencié en PCM 16 bits mono 48 kHz, maximum 10 min. Les sons procéduraux originaux sont utilisables librement sous CC0 dans la mesure permise par la loi ; le code reste GPL-3.0.

**Mix v3 :** le curseur 0–50 % représente un rapport RMS à la parole active (20 % ≈ −14 dB relatifs), non plus un gain arbitraire sur une piste souvent très faible. Les pistes sont calibrées, limitées en crête, bouclées, puis fondues entre scènes sans déplacer la narration. FFmpeg amix + limiteur combine les pistes avant normalisation LUFS. Un WAV d'ambiance silencieux déclenche une erreur explicite plutôt qu'un faux succès. Un aperçu « Voix + ambiance (30 s) » utilise le même mixer, disponible dès que la voix est générée. Le rapport audio_mix dans metadata.json indique la version du mix, les pistes utilisées et leurs niveaux RMS mesurés/calibrés par scène avant encodage.

**Migration :** avant v3, les règles locales donnaient systématiquement ambience=none, sans marqueur permettant de distinguer un silence volontaire d'une valeur par défaut. Ce cas ancien est interprété comme « Automatique » ; pour conserver un silence volontaire, sélectionner de nouveau « Silence volontaire » et enregistrer (ou volume 0). Les nouveaux silences explicites sont conservés. Le bouton « Ambiances auto » réapplique les ambiances automatiques à toutes les scènes après confirmation. Les anciens MP4 ne sont pas modifiés : relancer un rendu. Le cache TTS a changé de version et l'interface avertit lorsqu'un MP4 est antérieur au mix v3.

### LLM facultatif

```bash
# Dans .env : LLM_PROVIDER=ollama
docker compose --profile llm up -d --build
docker compose exec ollama ollama pull qwen2.5:1.5b
```

Ollama reçoit uniquement les passages et produit des annotations JSON validées ; le texte source n'est pas réécrit. GPU désactivé dans les requêtes. En cas d'erreur, les règles locales reprennent les annotations restantes. L'analyse heuristique est approximative ; relire les dialogues et émotions.

### Directeur artistique Gemini (optionnel)

```dotenv
LLM_PROVIDER=gemini
GEMINI_API_KEY=votre_cle_google_ai_studio
GEMINI_MODEL=gemini-2.5-flash
GEMINI_MIN_INTERVAL=4
GEMINI_MAX_REQUESTS=500
```

Ne pas mettre d'espace avant la clé réelle. Créer une clé dans [Google AI Studio](https://aistudio.google.com/apikey). Le worker appelle l’API officielle REST avec clé dans un en-tête, demande une réponse JSON structurée, conserve le texte original, tient compte du passage précédent et des voix déjà attribuées, sélectionne uniquement les voix installées, sept émotions, intensité, débit, prompt visuel anglais/français et ambiance. Les affectations restent cohérentes pour un nom de personnage identique. Les limites sont configurables (budget de requêtes par analyse, intervalle minimal, timeout) ; en cas d'erreur, absence de clé, quota, refus ou modèle indisponible, le reste de l'analyse utilise les règles locales. Le modèle 2.5 Flash peut ne pas être accessible aux nouveaux comptes ; modifier GEMINI_MODEL selon les modèles autorisés sur votre compte. Avec LLM_PROVIDER=auto (nouveau défaut), Gemini est sélectionné seulement si GEMINI_API_KEY est configurée ; sans clé, rules est utilisé. LLM_PROVIDER=rules désactive tout appel externe même si une clé existe. L’interface indique le provider demandé et la provenance réelle des annotations. Le niveau gratuit dépend du compte, du modèle et des quotas et n'est pas garanti ; ne pas activer de facturation si vous souhaitez éviter tout coût. Voir [tarification](https://ai.google.dev/gemini-api/docs/pricing) et conditions de traitement des données. **Le texte des passages et le contexte sont transmis à Google si Gemini est activé : ne pas envoyer de texte confidentiel sans autorisation.** Ollama et rules restent 100 % locaux.

Après modification des variables : `docker compose up -d --build --force-recreate`.

## Vidéo et synchronisation

H.264, 1920×1080, 30 fps, yuv420p, AAC stéréo 48 kHz 192 kb/s, MP4 faststart. Ken Burns et fondus croisés visuels de 0,35 s au maximum entre illustrations (sans chevauchement audio, pour conserver les durées exactes). Les clips sont encodés indépendamment ; audio PCM assemblé et complété à la frontière exacte de chaque frame. Loudnorm deux passes, cible -16 LUFS par défaut (modifier LOUDNESS_LUFS=-14 si souhaité), true peak -1.5 dBTP. SRT externe, timestamps mesurés par réplique. Chapitres MP4 intégrés et texte YouTube exporté. YouTube exige notamment des chapitres suffisamment longs : fusionner les très courts chapitres si nécessaire. Mix d’ambiance non musicale facultatif ; aucune publication automatique.

## Ressources et exploitation

| Mode | CPU conseillé | RAM estimée |
|---|---:|---:|
| Heuristiques + Piper + illustrations | 4 vCPU | 4–6 Go |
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

Le code est GPL-3.0. Piper GPL-3.0, RQ BSD, Valkey BSD, Pillow HPND, FFmpeg selon configuration, eSpeak GPL. Les modèles et datasets ont des licences distinctes : vérifier les model cards et conserver les attributions (SIWIS dataset CC BY 4.0, LJ Speech dataset domaine public, [SIWIS model card](https://huggingface.co/rhasspy/piper-voices/blob/main/fr/fr_FR/siwis/medium/MODEL_CARD), [LJ Speech model card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/ljspeech/medium/MODEL_CARD)). Ne pas utiliser de modèles avec des conditions incompatibles avec votre usage. Les livres, traductions, illustrations et voix doivent être autorisés pour la création et la publication. Le texte reste dans le volume local avec rules ; transmis à Ollama ou à Google Gemini uniquement si le provider correspondant est activé. Les projets sont accessibles à tout utilisateur autorisé du studio.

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

Les volumes SQLite, projets, cache et voix sont conservés. Ne pas utiliser `docker compose down -v` sur un serveur de production. Les anciens rendus déjà exportés restent disponibles ; effectuer un nouveau rendu pour bénéficier des nouveaux réglages. Le test E2E CI inclut désormais ambiances, installation d’une voix officielle à la demande et narration arabe réelle avec Piper (la variante eSpeak n'effectue pas ce test arabe). Gemini est testé avec réponses simulées ; une clé réelle est nécessaire pour un test en ligne.

## Mise à jour v3 — rendu immersif

Après git pull, conserver .env et les volumes. Pour Gemini, ajouter explicitement LLM_PROVIDER=gemini (ou auto) et votre clé, puis docker compose up -d --build --force-recreate. Sans clé, les règles locales enrichies restent opérationnelles. Sur un ancien projet, « Recalibrer intensités » ajuste les valeurs existantes, « Ambiances auto » permet de remplacer les choix de fond, puis « Générer la vidéo » produit un nouveau MP4. Pour une nouvelle analyse Gemini complète, utiliser « Analyser » (confirmation requise, recrée les annotations). Les anciens exports ne sont pas retouchés automatiquement.

Les workflows réussis mettent à disposition les MP4, SRT et rapports générés (échantillons français et arabe Piper) dans les artifacts GitHub Actions pendant 7 jours pour permettre une vérification à l’écoute.
