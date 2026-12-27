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

Ouvrir http://127.0.0.1:8080. Sur un serveur distant, garder le bind local et utiliser un tunnel SSH : `ssh -L 8080:127.0.0.1:8080 utilisateur@serveur`. Pour un reverse proxy HTTPS, définir impérativement STUDIO_PASSWORD (authentification Basic), préserver l'en-tête Host, et contrôler l'accès réseau. Le studio est mono-utilisateur, pas un SaaS multi-tenant. Ne pas exposer Valkey, les volumes, ni Ollama sur Internet.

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

Piper 1.9.0 utilise ONNX Runtime CPU. Français SIWIS, anglais LJ Speech. Au premier démarrage le worker télécharge les modèles si absents. Préinstaller les fichiers .onnx et .onnx.json dans le volume voices si le serveur est hors ligne. Pour l'arabe, eSpeak NG est le repli si PIPER_VOICE_AR n'est pas renseigné ; sa voix est robotique. Une deuxième voix Piper par langue est configurable avec PIPER_CHARACTER_FR/EN/AR. Aucun clonage vocal.

Les sept émotions sont neutre, heureux, nerveux, triste, en_colere, tendu, sarcastique. Une modulation post-TTS agit sur la vitesse, le pitch (indépendamment du débit), l'EQ et les silences ; l'intensité interpole les réglages. Elle ne constitue pas un modèle émotionnel neuronal. Les répliques sont découpées en unités de 35 mots au maximum ; les timestamps proviennent de la durée réelle du PCM, pas d'un alignement phonème à phonème.

`TTS_PROVIDER=espeak` permet un mode rapide sans modèles, moins naturel. `TTS_PROVIDER=command` exécute un wrapper local administrateur : `TTS_COMMAND=/opt/tts-wrapper --text {text_file} --output {output} --emotion {emotion} --language {language} --speaker {speaker}`. Le wrapper doit écrire un WAV. Un moteur expressif CPU (Bark, StyleTTS2, XTTS si licence appropriée) peut être installé séparément ; aucune intégration native, aucun modèle lourd inclus. Ne pas utiliser XTTS pour une exploitation commerciale sans vérifier sa licence.

### Illustrations

Le mode procédural génère de nouvelles compositions vectorielles raster originales (relief, ciel, forêt, silhouettes urbaines, palette émotionnelle), semées par scène/prompt/révision. Ce ne sont pas des images diffusion photoréalistes et la compréhension visuelle est limitée à des règles simples. Aucun réseau ni asset tiers nécessaire.

`IMAGE_PROVIDER=assets` choisit des images dans /data/assets par mots-clés du nom de fichier, sinon repli procédural. Fournir uniquement des images libres ou autorisées. Exemple : `docker compose cp ./assets worker:/data/assets`.

`IMAGE_PROVIDER=command` permet de brancher un wrapper CPU local, par exemple stable-diffusion.cpp compilé sans CUDA :
`IMAGE_COMMAND=/opt/sd-wrapper --prompt {prompt} --output {output} --seed {seed}`.
Ce wrapper est à installer et monter par l'administrateur (Compose override) ; il doit écrire un PNG. Résolution suggérée 512×512 ou 768×448 et upscaling simple. Le mode diffusion n'est pas installé par défaut. Les poids peuvent avoir des restrictions différentes du logiciel.

### LLM facultatif

```bash
# Dans .env : LLM_PROVIDER=ollama
docker compose --profile llm up -d --build
docker compose exec ollama ollama pull qwen2.5:1.5b
```

Ollama reçoit uniquement les passages et produit des annotations JSON validées ; le texte source n'est pas réécrit. GPU désactivé dans les requêtes. En cas d'erreur, les règles locales reprennent les annotations restantes. L'analyse heuristique est approximative ; relire les dialogues et émotions.

## Vidéo et synchronisation

H.264, 1920×1080, 30 fps, yuv420p, AAC stéréo 48 kHz 192 kb/s, MP4 faststart. Ken Burns et fondus croisés visuels de 0,35 s au maximum entre illustrations (sans chevauchement audio, pour conserver les durées exactes). Les clips sont encodés indépendamment ; audio PCM assemblé et complété à la frontière exacte de chaque frame. Loudnorm deux passes, cible -16 LUFS par défaut (modifier LOUDNESS_LUFS=-14 si souhaité), true peak -1.5 dBTP. SRT externe, timestamps mesurés par réplique. Chapitres MP4 intégrés et texte YouTube exporté. YouTube exige notamment des chapitres suffisamment longs : fusionner les très courts chapitres si nécessaire. Aucun ajout de musique ni de publication automatique.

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

Le test média local utilise Flite pour produire une vraie parole de test et vérifie format, AAC, durée, chapitres et SRT. Le test HTTP vérifie la file d'attente et Piper réel si configuré par défaut. GitHub Actions exécute deux variantes Compose : eSpeak (sans téléchargement de modèle vocal à l'exécution) et Piper (téléchargement des voix), puis lance le test HTTP dans chacune.

## Licences, confidentialité, droits

Le code est GPL-3.0. Piper GPL-3.0, RQ BSD, Valkey BSD, Pillow HPND, FFmpeg selon configuration, eSpeak GPL. Les modèles et datasets ont des licences distinctes : vérifier les model cards et conserver les attributions (SIWIS dataset CC BY 4.0, LJ Speech dataset domaine public, [SIWIS model card](https://huggingface.co/rhasspy/piper-voices/blob/main/fr/fr_FR/siwis/medium/MODEL_CARD), [LJ Speech model card](https://huggingface.co/rhasspy/piper-voices/blob/main/en/en_US/ljspeech/medium/MODEL_CARD)). Ne pas utiliser de modèles avec des conditions incompatibles avec votre usage. Les livres, traductions, illustrations et voix doivent être autorisés pour la création et la publication. Le texte reste dans le volume local, transmis uniquement à l'Ollama configuré s'il est activé. Les projets sont accessibles à tout utilisateur autorisé du studio.

Références : [Piper CPU CLI](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/CLI.md), [RQ retries](https://python-rq.org/docs/exceptions/), [FFmpeg filters](https://ffmpeg.org/ffmpeg-filters.html).
