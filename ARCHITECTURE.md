# Musester 5 — architecture et décisions

Ce document répond aux points du brief (§22) : ce qui a été réutilisé, l'architecture retenue, les incohérences relevées, le modèle de données, le fonctionnement du moteur, les capacités réelles des API et les décisions encore ouvertes.

## 1. Ce qui a été réutilisé de la v4

| Élément | Sort |
|---|---|
| Hébergement Render (API Flask) + Vercel (front statique) + Neon (Postgres) | Conservé, aucun changement d'infra |
| OAuth Spotify + session par bearer token (contournement Safari ITP) | Conservé, avec scopes étendus |
| Abstraction SQLite (dev) / Postgres (prod) | Conservée, avec pool de connexions et helpers |
| Jobs longs en thread + poll (survit au verrouillage du téléphone) | Conservé, simplifié |
| Paroles lrclib + détection de langue | Conservé, et le flag « instrumental » est désormais exploité |
| Classification « tout ou rien » par prompt, playlists `IA-` fixes, sync source → cible, embeddings | **Remplacés** par le moteur hybride |
| spotipy | **Remplacé** par un client HTTP écrit contre l'API actuelle (spotipy appelle des endpoints retirés) |
| Last.fm | **Remplacé** par Deezer : l'API Last.fm exige désormais un abonnement Pro pour cette clé |

## 2. Architecture

```
api/
  engine/        moteur pur (aucun IO) : testable sans Spotify ni IA
    vocab.py       vocabulaire fixe : familles → univers, contextes, moods, statuts
    params.py      tous les poids et seuils (surchargés par l'utilisateur)
    fit.py         compatibilité morceau ↔ contexte, ambiance, cohérence
    compose.py     composition de la journée
    waves.py       vagues de likes
    retention.py   règle de rétention des playlists
    data.py        (seul IO du moteur) chargement du catalogue depuis la base
  ingest/        alimentation de la base
    library.py     likes, albums, artistes suivis, tops, écoutes récentes
    classify.py    enrichissement (Deezer + lrclib) et classification IA
    discovery.py   pool de découverte (3 niveaux)
    prep.py        orchestration, reprenable
  daily/
    questions.py   questions du jour, habitudes, texte libre
    generate.py    intentions → moteur → Spotify → historique
  services/      clients : spotify, deezer, llm, lyrics, auth, jobs
  tests/         moteur (14 tests) + flow complet avec Spotify simulé (3 tests)
web/             front mobile-first, vanilla JS
  polices/       Figtree + Geist Mono auto-hébergées (licences OFL jointes)
  marque/        favicon, icônes d'app, symbole animé du splash
.github/workflows/collect.yml   collecte horaire des écoutes
```

**Direction artistique (5.10)** : fond quasi noir (`#0A0A0B`), un seul vert (`#1FE27A`) réservé à l'action principale de l'écran ; le blanc marque ce qui est sélectionné (filtres, segments). Chaque moment a sa couleur (`--ctx-*`) et une pochette générée (`.mcover`) ; les catégories du mix ont les leurs (`--mix-*`), les statuts aussi (`--st-*`). Feuilles teintées par la couleur du moment ou de la pochette, toasts blancs avec « Annuler », feuille de confirmation à la place de `confirm()`, squelettes à la place des spinners. Tout est dans `web/styles.css` (jetons en tête de fichier).

**Qualité des playlists (5.14)** : mesurée sur ta bibliothèque par un banc d'essai (12 journées : ressemblance moyenne entre titres, entre titres voisins, doublons). Trois changements : (1) jamais deux fois le même titre dans les playlists d'un même jour, sauf pour compléter une playlist trop courte ; (2) cohésion locale : un titre doit ressembler à ses plus proches voisins dans la playlist, pas seulement à sa moyenne (cohérence ×2,5, plancher 0,6) ; (3) ordre de lecture par enchaînements : chemin glouton + 2-opt qui minimise l'écart entre titres voisins (son, genre, énergie, même artiste) tout en suivant la courbe d'énergie du moment. Ressemblance entre voisins 0,60 → 0,77, pire enchaînement 0,33 → 0,48, doublons 0,75/jour → 0. Le nom des playlists ne porte plus la date (elle est dans la description) ; l'humeur n'est plus demandée pour toute la journée (texte libre).

**Partir de titres (5.15)** : les 7 « moments » (travail, fond sonore…) disaient mal quel son on voulait (« recevoir ou jouer » → musique de film). Le matin, on coche 1 à 4 titres parmi 9 propositions (titres écoutés ou aimés en ce moment, choisis pour sonner différemment les uns des autres, renouvelés chaque jour, `daily/seeds.py`) ou on en cherche un. Chaque titre donne une playlist « Autour de … » (contextes internes `sound1..4`) : candidats = ses ~120 plus proches voisins en son (seuil adapté au titre, `fit.sound_fits`), énergie voisine, thème = sa famille, lecture qui démarre par lui et s'enchaîne à partir de lui. Une seule version d'un même morceau par playlist. Le moment se dit en texte libre (« en fond pendant que je joue ») et ajuste voix / calme / énergie sans changer le son. Les découvertes manquantes viennent de proche en proche (radio d'artiste Deezer du titre, `discovery.around`). « Fais-moi confiance » prend les 2 premières propositions ; « Une playlist à partir de ce titre » ajoute une playlist. Les moments restent pour les permanentes, la radio et les jours composés avant 5.15. Banc d'essai (6 titres) : ressemblance entre titres 0,61 → 0,74, pire enchaînement 0,48 → 0,65.

**Titres regroupés, moment deviné (5.16)** : cocher N titres ≠ N playlists. Deux titres partagent une playlist s'ils ont assez de voisins en commun dans ta bibliothèque (≥ 25 %) ou des genres proches avec des sons assez voisins (`compose.group_sounds`, chaque titre doit aller avec tous ceux du groupe) ; la playlist puise alors dans les voisins de chacun (`group_fits`), cohérence avec la famille de chacun. Le nom dit ce qu'elle contient et quand l'écouter, deviné sans le demander (« Cinématique pour te poser », « Rap pour la route ») : moment = moyenne du jugement de chaque titre (`guess_moments`) ; la description cite les titres de départ et le moment. Seuls des titres dont l'extrait a été analysé sont proposés le matin, avec un bouton pour l'écouter.

**Règles qui pèsent, moments multiples, plancher (5.17)** : une règle n'interdit plus, elle freine (−1,6 pour un titre contraire à « exclure », −1 hors d'un « seulement » ; `rules.penalty`) ; un titre signalé par la vérification IA est freiné et remplacé s'il y a mieux. Un titre de départ que TU as choisi n'est jamais retiré et suspend, pour sa playlist, les règles qu'il contredit (« jamais de rap sauf indication contraire » + Misa Misa coché). Un titre choisi par Musester respecte les règles. Texte libre à plusieurs moments (« focus la journée et sport le soir ») : chaque moment va à la playlist dont les titres lui conviennent le mieux (≥ 0,55), sinon une playlist de plus part d'un de tes titres aimés qui lui va (`compose.assign_moments`) ; chaque playlist prend ses propres réglages (énergie, voix, calme, durée) et le nom suit le moment. Jamais moins de 15 titres : on élargit hors du style aux titres les plus proches.

**Exploration de proche en proche, en continu (5.18)** : Deezer refuse les appels venant de Render (IP de datacenter) — les voisins « en direct » (radio découvertes, découvertes autour d'un titre) n'y trouvent rien. Donc chaque nuit, dans le workflow `audio-analysis` (GitHub Actions, où Deezer répond), `tools/crawl/crawl.py` choisit ~8 artistes d'ancrage (écoutes et likes des 30 derniers jours, et voisins trouvés les nuits précédentes que tu as écoutés : le pas suivant de la marche ; un ancrage se repose 10 jours), parcourt leur radio d'artiste et note ~80 candidats (jamais déjà likés / écoutés / proposés, ni reprise d'un titre que tu as) dans `crawl_candidates`. La collecte horaire du serveur les retrouve sur Spotify (40/h) et les ajoute au pool (source `crawl`, « Proche de … ») ; la préparation les classe (IA), l'analyse audio de la nuit suivante leur donne leur empreinte. Pool plafonné à 2 500 titres explorés actifs ; les titres proposés sans jamais être écoutés passent au repos comme les autres découvertes. Coût : ~80 classements IA par nuit.

**Playlist à partir d'un titre, toujours nouvelle (5.19)** : « Playlist à partir de ce titre » crée toujours sa propre playlist (le titre est `solo` : jamais regroupé avec les titres du matin) et accepte un petit message optionnel (« rock doux »). Le message est interprété comme le texte libre (énergie, calme, voix, familles à privilégier / éviter) mais pour cette playlist seule : il règle le profil de son (qui pèse alors deux fois plus), donne un bonus aux familles demandées, pénalise ce qui est trop énergique ou lourd si tu demandes du calme, et devient le nom de la playlist. Le matin, « Autres titres » remplace les propositions non cochées en gardant celles cochées (et la diversité tient compte de ces dernières).

**Messages qui comptent vraiment, notoriété, remplacements (5.20)** :
- *Notoriété* : chaque titre porte la notoriété de son artiste (`fame`, 0–100). Elle vient des fans Deezer (`artists.nb_fan`, remplis chaque nuit par `tools/crawl/crawl.py`, Deezer refusant Render : ≈ 20·log10(fans) − 45), sinon de la plus haute popularité Spotify de ses titres (par titre, elle est trop bancale : 0 sur 13 % des titres, Stairway à 2).
- *Message « underground »* (`popularity: underground`) : pénalité de 0,05 par point de notoriété au-delà de 52 (Eminem ≈ −2,4). « Connu » fait l'inverse.
- *Message « planant / ambiance »* (`texture: ambient`) : vrai profil (familles ambient / film / néo-classique / électro acceptées et favorisées, chant au premier plan −1,2, énergie et lourdeur pénalisées), et les titres calmes sans chant de toute la bibliothèque entrent en lice même loin du titre de départ. Un message qui demande un autre genre que celui du titre élargit le cercle de voisins (×2,5).
- Dits en fin de questions, « underground » et « planant » valent pour toutes les playlists du jour sans message propre.
- *Remplacements* (« pas ici ») : le message de la playlist s'applique aussi au remplaçant ; les sosies en son et les artistes des titres retirés reculent ; une correction par playlist à la fois (verrou par playlist : deux « pas ici » rapides donnaient le même remplaçant). Sur une playlist « Autour de », plus de correction de contexte (l'emplacement sound1… change de titre chaque jour) ni de fiche marquée « vérifiée ».
- *Validation* : une caractéristique où tes réponses ont nettement tranché (≥ 15 réponses, écart ≥ 30 points) n'est plus demandée ; la danse n'a plus que 3 choix.
- `norm` garde les lettres non latines (les titres cyrilliques devenaient tous '' et passaient pour la même chanson).

**Scènes, playlists depuis un titre, données réparées (5.21)** :
- *Scènes* (`engine/scene.py`) : proximité 0–1 entre deux titres. Sources : artistes proches selon Deezer (`artist_related`, 25 par artiste, récupérés la nuit par `tools/crawl/crawl.py` ; lien direct ou voisins en commun), featurings de la bibliothèque, pas de l'exploration nocturne, et le sous-genre de l'IA rattaché à une scène (`subgenre_scenes` : 382 sous-genres → 95 scènes, regroupés par l'IA, les nouveaux complétés à la collecte horaire) avec ses scènes voisines. Quand on connaît les proches des deux artistes et qu'ils ne se recoupent pas, un sous-genre voisin compte à moitié (Eminem « trap rap » n'est pas de la scène de CORPSE « trap metal »).
- *Poids* : écrasant pour une playlist depuis un titre (`SCENE_MODES` strict 3,2 / near 2,2 / open 0,9), 0,9 pour les playlists du matin (on n'y part que de 9 propositions). Hors scène (< 0,15) : pénalité supplémentaire. En strict / near, les titres sous le seuil de scène (0,5 / 0,3) n'entrent que pour atteindre 15 titres : la playlist peut être plus courte, avec un message, plutôt que remplie d'intrus. Même scène = cohérent même si la famille diffère.
- *Playlists depuis un titre* (`daily/from_track.py`, écran « Mes playlists ») : remplacent les permanentes (supprimées). Titre de ta bibliothèque ou de n'importe où sur Spotify (classé tout de suite par l'IA, ajouté au pool source `seed`). Réglages : durée, scène, découvertes, notoriété, énergie, voix, message libre. Gardées (`managed_playlists.status = 'kept'`), jamais touchées par la génération du matin ; « Régler » recompose dans la même playlist Spotify. La durée demandée fait foi (plus de minimum de 30 titres). Elles évitent les titres déjà dans les playlists du jour. Une ligne « J'ai compris : … » montre l'interprétation, corrigeable.
- *Exploration nocturne* : part aussi des titres de départ de la semaine (matin et playlists gardées) et de leurs 4 artistes les plus proches.
- *Données réparées* (`ingest/repair.py`, une fois chacune au démarrage) : corrections « pas ici » sur les emplacements sound* effacées (et les fiches marquées vérifiées à tort) ; réponses danse recomparées à la nouvelle conversion ; doublons du pool de découvertes (autre édition d'un titre liké ou écouté, deux éditions d'un même titre dans le pool : on garde la plus simple).
- *Conversions corrigées* : danse entendue par quantiles (`DANCE_CUTS`, calés sur la répartition de l'IA : avant, 58 % des titres « Carrément ») ; énergie en désaccord net sur un titre que l'IA connaît = moyenne des deux (juste à un cran sur 17/17 réponses). Les écoutes « depuis une playlist Musester » d'un titre qu'elle n'a jamais proposé (autoplay Spotify après la fin) ne comptent plus comme des succès.

**Radio cadrée, duels, répétitions (5.22)** :
- *Radio* : cadrée par la scène du titre de départ et des 3 derniers titres gardés (poids 2,4) ; les titres hors scène (< 0,15, ou < 0,3 pour une découverte) n'entrent que si la scène est épuisée. Une radio lancée depuis un moment s'accroche au premier titre que tu gardes (avant : saut d'un genre voisin à l'autre au moindre skip).
- *Duels* (`daily/duels.py`, bouton « Affiner » d'une playlist) : le titre de la playlist qui y colle le moins contre le meilleur candidat absent, présentés dans un ordre aléatoire avec leurs extraits. Candidat choisi → il remplace l'autre aussitôt ; titre gardé → le candidat n'est plus reproposé ici ; « aucun des deux » → le titre sort. Retenus (`duels`) : autour du même titre de départ, gagnants +0,6 (leurs artistes +0,2), perdants −1 (leurs artistes −0,35), en composition comme en remplacement. Plus simple à juger que « un peu / moyennement dansant ».
- *Répétitions dans la journée* : un titre apparaît dans 2 playlists du jour au plus ; la pénalité de doublon croît à chaque reprise (remplacements compris).

**Scène agrandie à la demande (5.23)** (`ingest/scene_fill.py`) : à la création ou au rafraîchissement d'une playlist depuis un titre, si la scène compte trop peu de titres pour la durée demandée (`shortfall`, marge ×2), on cherche tout de suite jusqu'à 45 titres : artistes proches du titre en base (`artist_related`) et proches de ces proches, triés selon la notoriété demandée ; à défaut (artiste sans proches connus), l'IA nomme la scène, retenue comme proches « ai: » ; candidats nocturnes de ces artistes ; titres principaux via la recherche Spotify (marche depuis Render). Ajoutés aux découvertes (source « scene ») puis enrichis et classés aussitôt (~45 s pour 25 titres). Les playlists du jour qui partent d'un titre passent par le même chemin (`discovery.around`, radio Deezer en complément quand elle répond). Côté composition : si la scène reste trop courte pour la durée, on élargit d'abord à la scène voisine (`SCENE_CUT_NEAR`) avant de raccourcir, et le plafond de titres « à explorer » ne s'applique pas.

**Redémarrages (5.12)** : au démarrage du process, les tâches restées « running » sont marquées interrompues (`jobs.mark_orphans`, un seul process gunicorn) ; l'app relance une fois d'elle-même une génération interrompue.

**Rôle de l'IA** (jamais décisionnaire sur la composition) :
- classer chaque morceau une fois, dans un vocabulaire fixe (`gpt-6.1-terra`, ~1 $ pour 1500 morceaux) ;
- reformuler chaque jour les questions (`gpt-6-luna`, < 0,1 centime) ;
- traduire le texte libre en ajustements structurés (`gpt-6-luna`) ;
- proposer chaque semaine des artistes « passerelles » (`gpt-6.1-terra`), toujours vérifiés sur Spotify.

## 3. Flux quotidien

1. **Ouverture de l'app** : un job de préparation démarre en arrière-plan, pendant que tu réponds. Il collecte les écoutes, fait la synchro incrémentale des likes, classe les nouveautés et rafraîchit la découverte une fois par jour.
2. **Mode auto** (contextes déduits des habitudes, par jour de la semaine) ou **mode guidé** (3 à 5 questions préremplies, formulées différemment chaque jour, dernière question en texte libre facultative).
3. **Génération**, en quelques secondes : le moteur compose, puis l'app crée ou réutilise les playlists Spotify, enregistre les propositions et applique la rétention.
4. Régénérer **une** playlist ou **toutes** réutilise les mêmes playlists Spotify et ne fait que remplacer leur contenu.

## 4. Le moteur

**Filtrage par contexte (« le contexte prime »)**. `fit ∈ [0,1]` = 50 % jugement direct de l'IA (0 à 3 par contexte) + 50 % profil calculé sur les caractéristiques (plages d'énergie et de lourdeur, voix, tempo perçu…). Des vetos durs s'ajoutent, par exemple : focus exclut lourdeur ≥ 4 ou paroles centrales ; sport exclut énergie ≤ 2. Sous le seuil (0,5), le morceau est exclu, **quel que soit son statut**.

**Score** (poids dans `params.py`, modifiables dans Réglages) :
- affinité : écoutes récentes avec demi-vie de 45 j, tops Spotify court/moyen/long terme, affinité artiste ;
- vague de likes ;
- priorité personnelle ;
- fraîcheur (pas entendu depuis longtemps) ;
- pénalité de répétition (proposé récemment, demi-vie 2,5 j) et pénalité légère si écouté dans les 36 h ;
- ambiance du jour et univers préférés ;
- un bruit contrôlé, pour qu'une régénération change vraiment.

**Composition, pas un tri**. Pour chaque playlist :
1. **Thème** = univers (rock/métal, pop/chanson, rap/soul, électro, cinématique, jazz/folk) qui concentre le plus de bons candidats compatibles. Les univers voisins restent admis, les univers éloignés sont exclus : pas de Hans Zimmer avec Electric Callboy.
2. **Incontournables** placés d'abord, dans la playlist compatible la plus adaptée (fit ≥ 0,6 et cohérente avec le thème). Si aucune ne l'est, le morceau n'est pas placé et c'est signalé. Jamais de playlist créée pour lui.
3. **Remplissage glouton** : à chaque pas, on prend le meilleur morceau **compte tenu de ce qui est déjà choisi**. Le calcul intègre :
   - la cohérence sonore avec la playlist ;
   - le plafond par artiste (3 par heure) et une pénalité douce au-delà ;
   - les artistes déjà utilisés dans la journée ;
   - les doublons inter-playlists, pénalisés davantage quand tu veux découvrir ;
   - un plafond doux par vague ;
   - des **quotas souples** de catégories.
4. **Durée** : on vise la durée du contexte (≥ 45 min). Si le stock compatible ne suffit pas, la playlist est plus courte et le message le dit. On ne force jamais.
5. **Ordre** : montée progressive (sport, matin), descente (détente), arc (route, soirée), mélange (travail), sans deux titres du même artiste à la suite.

**Catégories** (mix visible sur chaque playlist) : valeur sûre, like récent (vague), redécouverte (liké il y a plus de 120 j, pas entendu depuis 60 j), **déjà écouté** (pas liké mais écouté au moins 3 fois en 18 mois : familier, compté dans le quota « valeur sûre », jamais présenté comme une découverte et retiré du pool de découverte), artiste connu/titre nouveau, nouvel artiste. Les cibles dépendent du réglage découverte du jour et d'un facteur par contexte : le travail tolère moins de nouveauté que la route.

**Vagues de likes** : un trou de plus de 3 jours sans like, ou une vague qui dépasse 21 jours, ouvre une nouvelle vague. Poids = 0,12 + 0,88 × 2^(−âge / 45 j), l'âge étant compté depuis le dernier like de la vague. Le poids ne dépend pas de la taille de la vague, et les vieilles vagues gardent 12 %.

**Priorités, règle de conflit** : le niveau le plus précis gagne (morceau > album > artiste). « À éviter » sur un artiste invité (featuring) n'exclut pas le morceau. Exemple : un morceau marqué « à éviter » dont l'artiste est incontournable est exclu ; un artiste « à éviter » dont tu marques un titre favori laisse passer ce titre.

**Confiance** : IA plafonnée à 75 % (60 % si « medium », 40 % si l'IA ne connaît pas le morceau), correction humaine 90 %, valeur confirmée (✓) 95 %. Les corrections vivent dans une table séparée et ne sont jamais écrasées par une nouvelle analyse.

**Cohérence (5.3)** :
- **Nom** : d'après le **contenu final**, pas le thème visé. C'est la famille majoritaire en durée si elle dépasse 40 %, sinon l'univers majoritaire (≥ 55 %), sinon l'ambiance ou l'énergie (« calme », « énergique », « éclectique »). La répartition des genres est affichée sur chaque playlist.
- **Univers éloigné** : un joker doit avoir une cohérence ≥ 0,3 avec le thème et un univers compatible (affinité > 0,3). Un indispensable n'est jamais placé dans un thème d'univers éloigné (cinématique dans de la pop) : il est signalé comme non placé.
- **Ambiances par contexte** (`MOOD_PENALTY`, `engine/fit.py`) : par exemple, au travail, épique, triomphant, tendu, rageur et euphorique sont fortement pénalisés. La pénalité est divisée par deux pour un instrumental.
- **Remplissage** : la similarité sonore pèse 55 % de la cohérence (`sound_weight`), contre 45 % pour la famille. S'y ajoutent un bonus pour le même sous-genre (`weights.subgenre`) et un léger bonus pour la langue majoritaire de la playlist (`weights.language`, les instrumentaux sont neutres). Les titres très courts ou très longs pour le contexte reçoivent un frein doux (`track_length`, jamais une exclusion).
- **« Convient pour » gradué** : quatre états. Auto (IA), idéal = 3 → fit 0,9 ; possible = 2 → 0,7 ; à la rigueur = 1 → 0,55 ; exclu = 0.
- **« Dans tes titres du moment »** : réservé au top des 4 dernières semaines (`short_term`) et aux titres écoutés au moins 3 fois en 14 jours.

**Corrections depuis une playlist** (`daily/edit.py`) : « Pas idéal ici » (contexte à 1), « Jamais dans ce type de playlist » (contexte à 0), « Pas aujourd'hui » (écarté pour la journée, rien d'appris) et « Plus jamais » (statut « Pas pour moi »). Le titre retiré est remplacé à la même place par le meilleur candidat suivant (`pick_replacement`), sans recomposer la playlist. Les titres écartés pour la journée sont aussi exclus d'une régénération le même jour.

**Extension d'une correction** : après une correction sur une fiche (genre, caractéristique, contexte), l'app propose de l'appliquer aux autres titres likés de l'album ou de l'artiste, avec une liste à cocher. Ces corrections restent humaines et ne sont jamais écrasées par l'IA.

**Signaux d'écoute (5.5, `engine/signals.py`, pur)** :
- **Skips déduits**, jamais destructeurs : ils n'alimentent que la fatigue.
  - A. Un écart entre deux écoutes nettement plus court que la durée du titre signale une écoute partielle. La dernière écoute avant une longue pause est neutre.
  - B. Dans une playlist Musester écoutée dans l'ordre, un titre absent entre deux titres remontés (saut de 4 au plus) a été passé.
  - C. Dans l'historique importé, `reason_end = fwdbtn` est un vrai skip, alors que `endplay` ou `logout` signalent un arrêt de l'écoute.
  - Spotify ne documente pas si `played_at` marque le début ou la fin d'une écoute. La convention est déduite des données : l'écart entre deux écoutes colle-t-il à la durée du titre précédent ou du suivant ?
- **Fatigue** : exposition courte (demi-vie 10 j, écoutes + skips) divisée par la tolérance du titre (5, J'adore 7, Indispensable 9, × 0,7 si non liké). La pénalité est logistique (`1 / (1 + e^(−6(f−1)))`, nulle sous f = 0,5) et retirée du score (`weights.fatigue`). Elle redescend seule quand on arrête d'écouter : c'est la rotation automatique.
- **Momentum** : écoutes des 14 derniers jours comparées aux 14 précédents (bonus si elles montent).
- **Phase** par titre : découverte → en boucle → plateau → saturé → en sommeil → retour en grâce (bonus `weights.revival`, raison affichée « Retour en grâce »).
- **Écoute en boucle** (même titre deux fois de suite) : fort bonus d'affinité, et elle compte moitié moins dans la fatigue.
- **`context_uri`** : une écoute depuis une playlist Musester est un signal positif fiable. Elle renforce l'affinité, et la qualité d'une découverte. L'Historique affiche, pour chaque playlist, jusqu'à quel titre elle a été écoutée.
- **Découvertes en pause** : une découverte n'est comptée « ignorée » que si l'écoute de la playlist a dépassé sa position (colonne `proposals.position`). Un titre jamais atteint est neutre.

**Historique complet** (`ingest/history_import.py`, Réglages → Historique complet) : import de l'export Spotify « Extended streaming history » (zip ou fichiers JSON `Streaming_History_Audio_*`). Les podcasts et vidéos sont ignorés. Une écoute déjà collectée par l'API (même titre, horodatage dans la fenêtre de l'écoute exportée, ± 15 s) est **complétée** (durée écoutée, raisons de début et de fin, aléatoire, appareil), pas dupliquée. Réimporter ne crée aucun doublon. Les écoutes de moins de 30 s comptent comme des skips, pas comme des écoutes. Les titres inconnus écoutés au moins 3 fois sont récupérés sur Spotify, puis classés à la préparation suivante, comme tous les titres « déjà écoutés ». Ensuite, la collecte horaire suffit à tenir l'historique à jour.

**Confort (5.7)** :
- **Moment de la journée** (`engine/signals.py`, réglage « Selon le moment de la journée », `moment_prefs`) : écoutes et skips de chaque titre comptés par moment (matin 5-12 h, journée 12-18 h, soir), par jour (semaine / week-end) et par appareil (historique importé), à l'heure locale (`tz`). Si les skips récents se concentrent nettement à un moment (≥ 70 % des skips, taux de skip au moins double d'ailleurs), ils sortent de la fatigue globale et deviennent un frein **local** (`weights.moment`) : appliqué seulement aux contextes écoutés à ce moment-là. Le moment de chaque contexte part d'un a priori (fête = soir, travail = journée…) corrigé par tes écoutes réelles depuis les playlists Musester (`proposals.context`). La fiche du titre dit « Tu l'écoutes surtout le soir » / « Tu le passes surtout le week-end ».
- **À approfondir** (`daily/suggest.py`, Mes goûts → À approfondir) : artistes très écoutés ou likés dont tu connais peu de titres, albums enregistrés jamais écoutés, artistes découverts grâce à Musester puis adoptés. « À explorer » pose le statut et va chercher aussitôt quelques titres inconnus (`discovery.explore_now`) ; le moteur en distille au plus `deepen_per_day` (3) par jour, toutes playlists confondues. « Pas maintenant » masque la suggestion 60 jours.
- **Playlist à partir d'un titre** (fiche du titre, ou question « Un titre ou un artiste en tête ? ») : le point de départ entre dans l'intention du jour. Le contexte du jour qui lui va le mieux le reçoit, son genre devient le thème, la playlist démarre par lui et les candidats sont classés par ressemblance sonore (`weights.seed`). Depuis la fiche, seule cette playlist est refaite.
- **Questions** (~1 min, toutes préremplies d'après tes dernières réponses) : contextes, ambiance, énergie (`energy_shift`), temps d'écoute prévu (durées × 0,6 à 2,2), découverte **par playlist** (`discovery_by_ctx`), univers (un jour sur deux), un genre à éviter (`avoid_families`), un titre ou artiste de départ, texte libre.
- **Recherche dans une playlist** : filtre côté app (titre, artiste).
- **Récupérer l'activité récente** (Réglages, `POST /api/collect`) : même collecte que le passage horaire (écoutes + nouveaux likes), puis recalcul des signaux ; les nouveaux likes lancent l'analyse. « Resynchroniser toute la bibliothèque » est l'ancien « Tout remettre à jour » (préparation complète).
- **Nouvelles sorties** : les trois niveaux de découverte ne les couvraient pas (albums au hasard des artistes à explorer, titres phares). Ajout d'une source `new_release` : sorties de moins de 2 mois des artistes que tu écoutes le plus, 1 à 2 titres chacune, raison « Nouvelle sortie de … ».

**Mode radio (5.8, `daily/radio.py`)** : Musester choisit le titre suivant pendant que tu écoutes.
- Emplacement dédié « Musester · Radio » (`managed_playlists.status = 'radio'`, hors des emplacements du jour) : 3 titres de départ (composés comme une playlist du contexte choisi, ou à partir d'un titre), lecture lancée dessus.
- Spotify ne permet que d'**ajouter** à la file d'attente : 2 à 3 titres d'avance seulement, complétés dès qu'il en reste moins de 2, pour pouvoir changer de direction vite. Chaque ajout est choisi par `pick_replacement` dans la continuité sonore des derniers titres écoutés (hors skips), et compte comme une proposition (mémoire de répétition, `proposals.category = 'radio'`, exclue de la mise en pause des découvertes).
- Skip = changement de titre avant la moitié du précédent (durée écoutée estimée entre deux relevés). Les skips sont enregistrés dans la table `skips` et nourrissent la fatigue comme les autres. Après 2 skips d'affilée : changement de direction, vers un genre voisin pas encore essayé, sinon un cran d'énergie.
- Relevé toutes les 20 s par l'app ouverte (`POST /api/radio/tick`) : l'instance Render peut dormir. Si autre chose joue sur Spotify, la radio se met en veille et n'ajoute rien.
- Nécessite Spotify Premium et les autorisations `user-read-playback-state` / `user-modify-playback-state`. Elles sont demandées à la connexion mais restent facultatives : leur absence n'affiche pas le bandeau « reconnexion nécessaire », seulement un bouton dans le panneau radio.

**Radio à partir d'un titre (5.11)** : elle suit le *son* du titre, pas une catégorie. Score = similarité sonore (empreinte Essentia + caractéristiques) au titre de départ, mêlée à celle des titres gardés depuis (l'ancrage passe de 0,8 à 0,35 au fil de l'écoute), + proximité de genre + goût ; pas deux fois le même artiste en 3 titres ; deux skips d'affilée → pénalité croissante pour ce qui ressemble aux titres passés. Le moment est facultatif (« D'après le titre », par défaut) : choisi, il n'écarte que ce qui y est exclu. Trois dosages (5.12) : « Mes titres » (likés ou déjà écoutés), « Un peu des deux » (~1 titre sur 3 inconnu), « Découvertes » (que de l'inconnu) ; avec un titre de départ, les découvertes se font de proche en proche (5.13) : voisins du dernier titre gardé via la radio d'artiste Deezer, jamais écoutés ni likés, vérifiés sur Spotify, sans passer par le pool ; un skip fait repartir du titre gardé précédent. Un titre inconnu doit ressembler au point de départ (≥ 0,6), sinon un de tes titres le remplace ; une même chanson (versions, reprises) ne passe qu'une fois. Avant, le titre ne servait qu'aux 3 premiers morceaux et un moment où il est exclu (« Misa Misa » en fond sonore) emmenait la radio ailleurs.

**Écoute audio + IA (5.9, `engine/audio.py`, `tools/essentia/analyze.py`, `daily/arbitrate.py`)** : la classification est le pilier de tout, et l'IA ne connaît pas un tiers de la bibliothèque (rap allemand ou russe, phonk, artistes de niche) : sur ces titres, elle devine.
- **Mesure** hors serveur (Render n'a ni la mémoire ni TensorFlow) : `analyze.py` depuis ton PC, ou le workflow `audio-analysis` (chaque nuit, et manuel). Extrait de 30 s pris sur Deezer par ISRC (même enregistrement ; 79/80 trouvés sur un échantillon de tes likes), sinon par recherche Deezer, sinon iTunes. Les modèles Essentia mesurent : voix / instrumental, dansant, 4 humeurs, éveil / valence (DEAM), BPM, plus une empreinte discogs-effnet (1280 dims, réduite à 64 par projection aléatoire fixe). Table `audio_analysis`, incrémentale ; un titre sans extrait est retenté au bout de 30 jours. Comptez 1,5 à 2,5 s par titre.
- **Valeurs** : les probabilités brutes sont stockées, et la correspondance vers les échelles Musester est faite à la lecture (`derive`), donc modifiable sans réanalyser. L'énergie combine l'éveil, l'agressivité, l'absence de détente et la danse ; elle a été réglée sur 46 titres connus. Sur un titre agressif, une voix noyée dans les guitares saturées passe facilement pour de l'instrumental : le seuil « instrumental » y monte à 0,95.
- **Rôles** (`fuse`) : l'audio fait foi pour ce qu'il entend (voix, énergie, danse, tempo) quand l'IA ne connaît pas le titre ou doute. Quand les deux valeurs sont à un cran l'une de l'autre, la finesse de l'IA est gardée. L'IA garde le genre, le sous-genre, les paroles et les contextes ; tes corrections passent avant les deux. La fiche affiche « entendu » quand c'est l'audio qui décide, et « IA : … · écoute : … » sous chaque caractéristique.
- **Sans analyse audio** (nouveau like pas encore passé à l'écoute, ou titre sans extrait) : le titre garde la classification IA seule et reste candidat partout.
- **Ressemblance sonore** : les empreintes sont centrées sur la moyenne de ta bibliothèque, puis normées. Sans ce centrage, deux titres quelconques se ressemblent déjà à 0,4. La cohérence d'une playlist, le titre de départ, les remplacements et la radio utilisent ½ caractéristiques + ½ empreinte (`audio.emb_weight`) quand les deux titres ont une empreinte, et les caractéristiques seules sinon.
- **À trancher** (Mes goûts) : il liste les contradictions nettes (énergie à 2 crans ou plus d'écart, chanté contre instrumental, dansant contre pas dansant), classées par impact (likés, beaucoup écoutés, souvent proposés d'abord), avec l'extrait à écouter (`/api/preview/<id>`, une redirection vers un lien frais, puisque les liens Deezer expirent).
  - Chaque réponse est une correction humaine et une étiquette de vérité (table `arbitrations`).
  - « Je ne sais pas » retire seulement le titre de la liste.
- **Calibration** : à partir de 50 réponses (`audio.calib_min`), et 8 par caractéristique, on compte qui avait raison, de l'IA ou de l'écoute (à un cran près). Avec 10 points d'écart ou plus, le gagnant tranche les désaccords sur cette caractéristique, y compris pour les titres que l'IA connaît, avec son taux de justesse comme confiance.
- Réglage `audio.use` : 0 revient à l'IA seule.

## 5. Emplacements Spotify (« slots »)

- Propriété établie **uniquement** par la table `managed_playlists`. Le nom Spotify n'est jamais une preuve.
- L'app possède un nombre fixe de playlists Spotify (`slots`, 5 par défaut, au moins `max_playlists`). Chaque jour, celles dont on a besoin sont **renommées et remplies** (« Travail calme — 03/12/2026 »). Un contexte retrouve l'emplacement qu'il occupait la dernière fois : la playlist reste au même endroit, et le téléchargement hors ligne est conservé. Les emplacements inutiles sont **vidés et renommés** « Musester · libre », jamais supprimés.
- Logique pure dans `engine/slots.py` (`assign_slots`), testée dans `tests/test_engine.py` et `tests/test_flow.py`.
- Transition : les anciennes playlists quotidiennes servent d'emplacements. Celles au-delà de la capacité sont supprimées **une seule fois**, à la première génération.
- Une playlist supprimée à la main dans Spotify est recréée à la génération suivante.
- L'historique par jour vient des générations (`generations.summary`). La clé des propositions inclut le jour (migration automatique), pour que la réutilisation d'un emplacement n'efface pas l'historique de répétition.

**Longueur** : au moins `min_tracks` (30) titres, dans la limite de 1,6 × la durée visée. Remplissage en deux passes : d'abord le thème strict (titres likés et découvertes cohérentes), ensuite seulement un plancher de cohérence assoupli pour compléter. Chaque playlist garde un diagnostic (`diag` dans `explain` : titres compatibles avec le contexte, cohérents avec le thème, likés ou découvertes, plafonnés par artiste, complétés en souplesse). Une playlist trop courte l'explique avec ces chiffres.

## 6. Capacités réelles des API (vérifiées le 02/12/2026)

**Spotify** : cette app, existante et en Development Mode, garde pour l'instant l'ancien accès, Spotify ayant repoussé la coupure des endpoints pour les apps existantes. Le client gère les deux régimes.

| Endpoint | État |
|---|---|
| `/me/tracks`, `/me/albums`, `/me/following`, `/me/top/*`, `/me/player/recently-played`, `/search` | Utilisés |
| `/artists?ids=` (batch), genres | Fonctionnent ; fallback unitaire prévu |
| `/artists/{id}/top-tracks` | Fonctionne ; fallback Deezer prévu |
| related-artists | 404, remplacé par Deezer |
| audio-features, recommendations | Retirés, non utilisés |
| Playlists | Endpoints `/items` et `POST /me/playlists`, fallback vers les anciens chemins |

**Deezer** (gratuit, sans clé) :
- correspondance exacte par ISRC ;
- BPM réel quand Deezer le connaît (sinon rien n'est inventé) ;
- gain, rang de popularité, genres d'album ;
- artistes similaires et top titres.

**IA** : gpt-4.1-mini est déprécié (arrêt le 14/01/2027). Les modèles retenus sont `gpt-6.1-terra` et `gpt-6-luna`, via la Responses API en sortie JSON stricte. Modèles surchargeables par variables d'environnement (`MODEL_CLASSIFY`, `MODEL_LIGHT`, `MODEL_DISCOVERY`).

**Écoutes** : Recently Played ne remonte que les 50 dernières écoutes de 30 s ou plus. Une GitHub Action appelle `/api/cron/collect` toutes les heures, ce qui suffit puisque 50 titres représentent plus de 2 h d'écoute. « Écouté » veut dire « remonté par Spotify ». Les signaux d'appréciation sont le like (une découverte likée passe en statut « adopté »), l'écoute en boucle et l'écoute depuis une playlist Musester. Les skips sont déduits (voir § 4).

**Base Neon** : le compute se met en veille et coupe les connexions inactives. Le pool (`db.py`) valide par `SELECT 1` toute connexion restée inactive plus de 20 s avant de la rendre et jette les connexions mortes. Il active aussi les keepalives TCP et retente une fois les **lectures** qui échouent sur une erreur de connexion (jamais les écritures). Conseillé : l'URL « pooled » de Neon (hôte en `-pooler`) dans `DATABASE_URL` sur Render.

**Collecte protégée** : `/api/cron/collect` exige l'en-tête `X-Cron-Token`. Le jeton vient de `CRON_TOKEN` si cette variable est définie, sinon il est dérivé du secret Spotify (HMAC). Il est stocké dans le secret GitHub `CRON_TOKEN` utilisé par `collect.yml`.

**Réactivité** : les réponses de l'API portent `Cache-Control: no-store`, pour que Safari ne resserve jamais une fiche périmée. La fiche d'un titre réutilise un catalogue en cache (10 min, invalidé après chaque préparation et génération) et relit en base ce que tu as pu corriger à la main sur ce titre. Le front applique les corrections tout de suite, puis les confirme auprès du serveur et les annule en cas d'échec. Les requêtes de plus de 1,5 s sont journalisées (`slow …`).

## 7. Incohérences relevées dans le brief, et ce que j'ai fait

- Les §9/10/11 et §13/14/15 sont dupliqués. Traités comme une seule spécification.
- « Pas de tâche de fond » (§12.3) contre « collecte périodique » (§8.3) : la seule tâche planifiée est la collecte d'écoutes, qui ne génère ni ne supprime aucune playlist. Le nettoyage reste déclenché par la génération.
- Exemple de nommage « Rock énergique » contre l'exigence « comprendre le contenu » : retenu `<Contexte> <qualificatif>` (« Travail calme », « Route rock », « Détente cinématique », « Sport métal ») + date.
- « Ne jamais éliminer définitivement un morceau non écouté » : une découverte proposée 3 fois sans écoute est mise **en pause 45 jours**, pas rejetée. Les titres likés ne sont jamais mis en pause, seulement freinés par la pénalité de répétition.

## 8. Décisions que tu peux encore trancher (valeurs par défaut actuelles)

| Sujet | Défaut | Où le changer |
|---|---|---|
| Durées par contexte | travail 120, route 70, sport 60, détente 75, invités/fête 120, trajet 45, matin 50 min | Réglages → `durations` |
| Contextes du mode auto au départ (avant d'avoir des habitudes) | semaine : travail + route ; week-end : détente + route | apprend ensuite de tes choix |
| Paramètres des vagues | trou 3 j, étendue max 21 j, demi-vie 45 j, plancher 12 % | Réglages → `waves` |
| Emplacements Spotify | 5 | Réglages → `slots` |
| Titres « à explorer » distillés par jour | 3 | `deepen_per_day` |
| Préférences selon le moment | activées | Réglages → Le moteur |
| Part de découverte | 0,1 / 0,4 / 0,65 / 0,9 selon la réponse, × facteur du contexte | Réglages → `novelty_factor` |
| Pause des découvertes non écoutées | 3 propositions **dépassées** sans écoute → 45 j | `ingest/discovery.py` |
| Audio mesuré (Essentia) | branché : fait foi sur voix / énergie / danse / tempo quand l'IA doute ; empreinte = ½ de la ressemblance | `audio` (`use`, `emb_weight`, `calib_min`) |
