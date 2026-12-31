# dev-final — moteur créatif CPU expérimental

## Premier incrément : Stable Diffusion.cpp

Le fournisseur `stable_diffusion` est opt-in. Le défaut reste `procedural`.
Aucune dépendance lourde, aucun téléchargement ni publication automatique n'est
ajouté à la version stable. Le fournisseur reprend les arguments CPU utilisés dans
[Vulnexia AI Studio V2](https://github.com/Cy6er-Guy/Vulnexia-AI-Studio-V2/blob/main/backend/pipeline/visual_generation/cinematic.py).

Préparer un environnement de recette isolé, sans volumes de production, sans
Postiz et sans campagne active. Provisionner un exécutable Linux compatible
avec le conteneur Debian Bookworm et le modèle SD 1.5 dans le volume de modèles,
aux mêmes chemins pour web et worker. Le V2 construit sd-cli à partir du tag
`master-1346-a70c685`, CPU, sans CUDA/Vulkan; voir son Dockerfile.
Ne pas télécharger un binaire inconnu. Vérifier la provenance et calculer son
SHA-256 depuis la construction de confiance. Les poids attendus sont
[v1-5-pruned-emaonly.safetensors](https://huggingface.co/stable-diffusion-v1-5/stable-diffusion-v1-5),
SHA-256 `6ce0161689b3853acaa03779ec93eafe75a02f4ced659bee03f50797806fa2fa`.
Le moteur est MIT, les poids CreativeML OpenRAIL-M (restrictions d'usage).

Paramètres de recette (ne pas modifier la production) :

```dotenv
IMAGE_PROVIDER=stable_diffusion
SD_CLI=/models/visual/sd-cli
SD_CLI_SHA256=<empreinte-binaire-de-confiance>
SD_MODEL=/models/visual/v1-5-pruned-emaonly.safetensors
SD_STEPS=16
SD_THREADS=2
IMAGE_TIMEOUT=1800
```

Le rendu refuse un moteur/poids absent, une empreinte erronée, un code de sortie
non nul, un PNG illisible, une taille inattendue ou un résultat uniforme.
Aucun fallback procédural. Le cache inclut identité du modèle et du moteur,
prompt, style, paramètres et seed; la clé change également à chaque révision
d'image. Les ressources doivent être immuables pendant un job.
Les images sont produites en 768x448 (ou 448x768 si orientation portrait
demandée explicitement au fournisseur). Le contrôle ne garantit pas une
image artistiquement parfaite ni une cohérence exacte des personnages.
Dans le premier incrément l'orientation portrait n'était pas reliée aux Shorts ;
voir l'incrément 2 ci-dessous.

Tests du fournisseur avec un faux exécutable : erreurs, empreintes, taille,
cache, style, seed, image uniforme. Ce n'est pas une preuve d'inférence réelle.
Pour une recette hors production avec les ressources réelles :

```bash
python -m scripts.benchmark_creative image --output /tmp/studio-creative
```

Examiner les deux PNG, noter durée, mémoire de pointe et espace occupé
(`/usr/bin/time -v` si disponible). Aucun seuil de débit n'est présumé.

## Voix : candidats et comparaison

Le V2 dispose d'une implémentation Kokoro ONNX et d'un service Chatterbox CPU
isolé. Kokoro-82M est prioritaire pour sa taille, Chatterbox multilingue est
candidat si plus expressif et soutenable. Le pilote de comparaison est séparé
du pipeline : aucune voix de production n'est changée.

Dans un environnement de recette disposant de Piper, ses modèles et
`kokoro-onnx` (version compatible avec le V2, à verrouiller après installation),
provisionner les deux fichiers ONNX depuis la
[release model-files-v1.1](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1).
Le script vérifie les empreintes exactes reprises du V2, refuse l'audio
vide/silencieux et produit deux WAV du même texte français.

```bash
python -m scripts.benchmark_creative voice --output /tmp/studio-creative --kokoro-models /models/audio/kokoro
```

Comparer à l'écoute prononciation, rythme, ponctuation, dialogues et naturel.
Le rapport mesure temps réel et durée (chargement inclus). Les WAV sont
des voix brutes sans musique ni ambiance, pas des mix finaux. Kokoro-ONNX MIT,
Kokoro-82M Apache-2.0; la [liste des voix](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md)
identifie la voix française ff_siwis et le corpus SIWIS CC BY : vérifier et
respecter les obligations d'attribution avant diffusion. Ne pas masquer les
mentions légalement requises. Une seule voix française native identifiée;
ne pas prétendre avoir plusieurs acteurs français. Aucun clonage.
L'intégration expérimentale et ses limites sont documentées dans l'incrément 2.

## Cadence Shorts : plan de capacité

Objectifs indépendants par chaîne : 4 longs + 10 Shorts et 2 longs + 10 Shorts.
Soit 26 vidéos/jour, 182/semaine. 8 CPU logiques, 31 Gio de RAM, 30 Gio libres
selon dernier relevé de l'opérateur. Une file et une génération image à la fois
pour éviter concurrence avec Ollama et FFmpeg.

Hypothèse purement indicative : 6 longs × 45 min + 20 Shorts × 20 min =
670 min/jour avant génération d'images supplémentaire; avec 20% de marge,
il ne reste que 482 min pour les images. Pour 128 images/jour (hypothèse
8 par long, 4 par Short), cela implique environ 3,8 min/image au maximum.
Mesurer ces trois durées et les pics de RAM/disque avant de choisir la cadence.

Plan initial : quotas long/Short indépendants, créneaux
réservés durablement par format/chaîne, rotation équitable, histoire complète
ou extrait distinct (pas de répétition automatique), 1080x1920 avec
cadrage natif et sous-titres lisibles, protection/références des sources
jusqu'au dernier Short dérivé, puis confirmation de publication et rétention
existantes. Ne pas augmenter la cadence en cas d'incident, de quota YouTube
ou de manque de disque. Ne jamais activer automatiquement.


## Incrément 2 — Kokoro français et quotas séparés (expérimental)

### Voix française locale

Dans une installation **de recette isolée** (pas le serveur en production),
préparer les deux fichiers de la release indiquée plus haut sous
`/models/audio/kokoro`. Les empreintes SHA-256 sont intégrées au fournisseur,
qui refuse tout poids absent ou différent. Le paquet `kokoro-onnx==0.4.9`
n'est installé qu'avec le build optionnel du worker.

```dotenv
INSTALL_KOKORO=1
TTS_PROVIDER=kokoro
KOKORO_MODELS_DIR=/models/audio/kokoro
```

Construire le worker de recette (`docker compose build worker`), puis lancer
le benchmark comparatif déjà documenté. Le worker utilise ONNX Runtime CPU,
avec `CPU_THREADS` threads intra-op et un thread inter-op. Les modèles et
le cache restent locaux; aucun téléchargement automatique ni repli Piper.
La voix unique ff_siwis remplace explicitement les sélections Piper en mode
Kokoro. Pour l'anglais ou l'arabe, garder Piper : Kokoro refuse ces langues
dans cette intégration. Le pitch de la voix neuronale est conservé; les
modulations de tempo par scène sont limitées à 0,90–1,10, en plus de
l'ajustement de durée final existant. Les limites ambiance 12 % et cible
-16 LUFS restent celles du mix normal. Les obligations de licence et
d'attribution doivent être vérifiées avant usage commercial.

Les tests automatisés contrôlent les ressources simulées, la sélection,
le cache, le rejet des WAV invalides et le traitement FFmpeg réel.
Ils ne chargent pas les poids ONNX et ne prouvent ni qualité vocale réelle
ni tenue des performances sur le serveur OVH. Le benchmark utilise désormais
le fournisseur intégré, et compare deux WAV bruts du même texte.

### Quotas indépendants et vidéo verticale

Le mode `format=quota` est distinct des modes historiques `both` et
`derived`. Choisir « Quotas séparés » dans Autopilot, avec
`long_frequency=4` (ou 2 pour Archives du Mystère), `short_frequency=10`,
`lookahead_days=7`. Les réglages historiques restent inchangés par défaut.
Le calendrier inscrit chaque créneau avec un identifiant date/type/index,
et espace les créneaux dans le temps local, même aux changements d'heure.
Un changement de mode ou de quota ne remplace jamais les créneaux d'une
date déjà réservée sous un autre calendrier; ils apparaissent comme protégés.
Un créneau raté n'est pas rattrapé automatiquement. Une seule réservation
globale est active. Les histoires de la file manuelle sont consommées une
fois; les Shorts de ce mode sont des récits indépendants, non des extraits
du long. La protection des sources des anciens modes dérivés reste intacte.

Les Shorts du nouveau mode produisent directement un MP4 1080x1920 à 30 fps
et des sous-titres SRT de largeur réduite. Stable Diffusion reçoit
l'orientation portrait; les anciens fournisseurs d'images peuvent encore
fournir une image paysage recadrée. Les sous-titres restent des fichiers
séparés (pas de sous-titres incrustés ni d'envoi séparé à YouTube dans ce
lot). Les mêmes contrôles éditoriaux, audio et vidéo empêchent une
publication invalide. Le rendu de test depuis l'interface reste un long
pour ce nouveau mode.

Le mode quota reste bloqué par défaut au niveau serveur :
`AUTOPILOT_QUOTA_ENABLED=0`. La recette devra d'abord mesurer les
temps réels long/Short/image, l'espace maximum consommé et les quotas
YouTube/Postiz. Ne passer cette variable à 1 que dans un environnement
isolé avec un budget validé. Pour l'objectif 26 vidéos/jour avec 20 % de
marge, la somme quotidienne des temps mesurés doit rester sous 1152 minutes;
il faut également conserver une marge disque et tenir compte des médias
en attente de confirmation de publication. Les valeurs 4/10 et 2/10
calculent 98 et 84 créneaux/semaine, soit 182 au total, pas une garantie
de pouvoir les produire. Aucun changement de production automatique.
