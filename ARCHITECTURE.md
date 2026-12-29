# Musester 5 — architecture

Ce document décrit l'app telle qu'elle est. L'historique des choix est dans les messages de commit (une version taguée par changement notable).

## 1. Ce que fait l'app

- **Le matin** : tu coches 1 à 4 titres parmi 9 propositions (ce que tu écoutes ou aimes en ce moment, des sons variés), ou n'importe quel titre de ta bibliothèque. Les titres qui vont ensemble partagent une playlist ; chaque playlist démarre par son titre et reste dans son son. Trois questions préremplies (énergie, durée, découverte), un genre à éviter, et un texte libre facultatif (« underground », « focus la journée et sport le soir »…). « Fais-moi confiance » part des deux premières propositions.
- **Mes playlists** : une playlist gardée, construite autour d'un titre (de ta bibliothèque ou de tout Spotify) et de sa **scène**, avec des réglages (durée, fidélité à la scène, découverte, notoriété, énergie, voix, message). Rafraîchissable, supprimable.
- **Statistiques** (Réglages) : artistes et titres les plus écoutés, titres et artistes découverts grâce à Musester (proposés inconnus puis vraiment écoutés), titres likés grâce à lui, sur 1 mois, 6 mois ou 1 an (`daily/stats.py`).
- **Radio** (5.62) : un départ, puis Spotify enchaîne. À partir d'un titre (choisi, sinon ce qui joue sur Spotify, sinon le dernier écouté) et d'une demande en mots facultative, Musester choisit 8 titres qui sonnent comme lui (réglages comme pour une playlist depuis un titre : découvertes, scène, voix, notoriété), les met dans l'emplacement « Musester · Radio » et lance la lecture ; la lecture automatique de Spotify prend le relais. Plus de suivi pendant l'écoute (il n'avançait que tant que l'app restait ouverte à l'écran). Spotify ouvert mais rien en cours : la lecture vise l'appareil ouvert (téléphone d'abord).
- **Affiner une playlist** : « pas ici » (remplacé à la même place), « pas aujourd'hui », « plus jamais », et des **duels** « lequel va mieux ici ? » qui ajustent la playlist et sont retenus.
- **Mes goûts** : bibliothèque, découvertes, à approfondir, statuts (j'adore, incontournable, à explorer, pas pour moi), règles personnelles, fiches des titres corrigeables, et « À trancher » (désaccords entre l'IA et l'écoute audio).

## 2. Organisation du code

```
api/
  engine/        moteur pur (aucun appel externe), testable sans Spotify ni IA
    vocab.py       vocabulaire fixe : familles, univers, moments, moods, statuts
    params.py      poids et seuils (surchargeables dans Réglages)
    data.py        chargement du catalogue (seul accès base du moteur)
    fit.py         caractéristiques → vecteur sonore, compatibilité, ambiance
    scene.py       scènes : proximité entre titres (artistes proches, featurings, sous-genres)
    audio.py       mesures Essentia → valeurs Musester, fusion avec l'IA, calibration
    signals.py     écoutes → skips déduits, fatigue, momentum
    familiar.py    souvenir d'un titre : écoutes qui s'effacent (demi-vie d'un an)
    compose.py     composition des playlists, remplaçants
    rules.py       règles personnelles (pénalités, jamais d'interdiction)
    waves.py       vagues de likes
    slots.py       emplacements Spotify fixes des playlists du jour
  ingest/        alimentation de la base
    library.py     likes, albums, artistes suivis, tops, écoutes récentes
    classify.py    enrichissement (Deezer, lrclib) et classification IA
    discovery.py   pool de découvertes, reprise des candidats de la nuit
    scene_fill.py  agrandir une scène tout de suite (artistes proches → titres)
    history_import.py  import de l'historique étendu Spotify
    prep.py        préparation (reprenable) et collecte horaire
    cleanup.py     ménage automatique de la base
  daily/
    questions.py   questions du matin, habitudes, lecture du texte libre
    seeds.py       les 9 titres proposés le matin
    pipeline.py    chaîne commune à toute création : chercher → composer → vérifier
    generate.py    playlists du jour : intention → chaîne commune → Spotify
    from_track.py  « Mes playlists » depuis un titre
    edit.py        corrections depuis une playlist
    duels.py       duels « lequel va mieux ici ? »
    radio.py       radio
    arbitrate.py   « À trancher », extraits
    rules.py       règles : compilation par l'IA, vérification
    suggest.py     « À approfondir »
  services/      clients : spotify, deezer, llm, lyrics, auth, jobs
  tests/         moteur et parcours complets (Spotify simulé, SQLite)
web/             front mobile-first, JS sans framework
tools/
  crawl/         exploration nocturne (GitHub Actions) : fans, artistes proches, candidats
  essentia/      analyse audio nocturne (GitHub Actions)
.github/workflows/  collect.yml (toutes les heures), audio.yml (4 fois par jour, exploration la nuit)
```

## 3. Données

| Groupe | Tables |
|---|---|
| Catalogue partagé | `tracks`, `artists` (fans Deezer), `albums`, `artist_related` (proches Deezer, ou nommés par l'IA si inconnus), `subgenre_scenes` |
| Analyses partagées | `track_enrich` (genres Deezer, BPM, paroles, langue, tags d'auditeurs), `track_ai` (fiche IA), `audio_analysis` (Essentia) |
| Ton activité | `library`, `saved_albums`, `followed_artists`, `top_items`, `plays`, `skips` |
| Tes choix | `feature_overrides` (corrections), `arbitrations`, `track_reviews`, `priorities`, `duels`, `settings` (règles, réglages), `user_state` |
| Ce que l'app produit | `generations`, `managed_playlists` (`active`, `free`, `kept`, `radio`…), `proposals`, `discovery`, `crawl_candidates`, `daily_questions`, `jobs` |

Le schéma est créé au démarrage (`schema.py`) ; une colonne ajoutée plus tard à une table existante passe par la liste `COLUMNS`.

**Ménage automatique** (`ingest/cleanup.py`, par la collecte horaire, une fois par jour) : tâches terminées (30 j), questions du matin (14 j), générations (1 an), playlists disparues ou supprimées (6 mois), propositions (2 ans), skips (1 an), candidats de la nuit écartés ou jamais repris (3 mois), découvertes en double (30 j) ou ajoutées il y a plus de 2 ans sans jamais être écoutées ; puis titres, fiches, analyses, artistes et albums que plus rien ne référence (titres de plus de 30 jours). Jamais : écoutes, likes, corrections, règles, découvertes refusées.

## 4. Flux

- **Chaque nuit** (GitHub Actions, d'où Deezer répond) : `tools/crawl/crawl.py` remplit les fans et les artistes proches, et explore de proche en proche à partir de tes titres de départ récents et de leurs proches ; `tools/essentia/analyze.py` analyse les nouveaux titres (et de nouveau à 9 h 40, 15 h 40, 21 h 40 UTC, nouveaux comptes en premier).
- **Chaque heure** : `POST /api/cron/collect` (jeton `X-Cron-Token`) collecte les écoutes et les nouveaux likes, reprend les candidats de la nuit dans les découvertes, rattache les nouveaux sous-genres à une scène, lance l'analyse des titres non classés, retente les paroles manquées (lrclib coupe souvent sous la charge ; titre nu sans « feat. » ni « from … » ; un titre introuvable est retenté au bout de 60 jours, ceux qui y gagnent sont reclassés), puis fait le ménage du jour.
- **À l'ouverture** : une préparation (reprenable) synchronise, enrichit, classe et rafraîchit les découvertes pendant que tu réponds.
- **Génération du matin** : intention → si une playlist a une demande (message de son titre, texte du matin, voix) que sa scène ne sait pas servir, artistes de la scène qui y répondent cherchés et classés tout de suite (comme depuis un titre) → moteur → découvertes complétées si une playlist en manque (autour de son titre de départ) → vérification des règles par l'IA → synchronisation Spotify dans des emplacements fixes.
- **Création d'une playlist depuis un titre** : titre classé tout de suite s'il est nouveau ; si sa scène manque de titres pour la durée demandée, `scene_fill` va en chercher (artistes proches connus, ou nommés par l'IA ; candidats de la nuit ; titres principaux via la recherche Spotify), les classe aussitôt, puis compose. En « Le son d'abord », si tu as écrit ce que tu veux (« planant ») ou si le titre est presque seul dans sa scène, l'IA nomme des artistes qui répondent à la demande en gardant quelque chose de son son, tous genres confondus (découvertes source « open », pas retenues comme proches). Ce que tu demandes (message, voix) que la scène n'a pas en assez de titres — une scène bien fournie peut n'avoir presque rien de « planant » — : l'IA nomme des artistes de la scène qui y répondent (retenus comme proches). « Planant » et « chanté » ensemble ne s'excluent pas (dream pop). Voix : « chanté » (paroles qui comptent), « peu de chant » (voix discrètes ou en retrait, un titre chanté passe si ses paroles ne sont pas au premier plan), « sans paroles ».

## 5. Le moteur

**Pool** : likes, titres souvent écoutés sans like, découvertes actives. Chaque titre porte sa fiche (IA, corrigée par l'audio puis par toi), son vecteur sonore (caractéristiques + empreinte Essentia), sa catégorie (valeur sûre, vague récente, redécouverte, déjà écouté, titre inconnu d'un artiste connu, nouvel artiste), sa notoriété (fans Deezer, sinon popularité Spotify) et ses signaux d'écoute.

**Scène** (`engine/scene.py`) : proximité 0–1 entre deux titres, par « ou » probabiliste de deux sources :
- les artistes : lien direct dans les proches Deezer, featurings de ta bibliothèque, pas de l'exploration nocturne, ou voisins en commun ;
- le sous-genre de l'IA rattaché à une scène (même sous-genre, même scène, scène voisine). Quand les deux artistes ont des proches connus sans aucun recoupement, le sous-genre ne compte presque plus (Eminem « trap rap » n'est pas de la scène de CORPSE « trap metal »).

Poids : écrasant pour une playlist depuis un titre (`SCENE_MODES` stricte / proche / ouverte / tous styles — le genre ne compte plus, ce que tu demandes prime), modéré pour les playlists du matin. En stricte et proche, un titre hors scène n'entre pas ; si la scène ne suffit pas à tenir la durée, on élargit d'abord à la scène voisine (`SCENE_CUT_NEAR`, découvertes bienvenues) avant de raccourcir, avec un plancher de 15 titres.

**Score d'un titre** (poids dans `params.py`) : affinité (écoutes, tops, artiste), vague de likes, statut, fraîcheur, répétition récente, fatigue, momentum, retour en grâce, compatibilité au son de départ, message de la playlist (genres voulus ou refusés, underground / connu, planant, calme, voix ; les mots clés « doux », « planant », « sans paroles », « peu connus »… valent toujours la même chose quoi qu'en pense l'IA, « sans paroles » seulement s'il est écrit, et pour cette playlist seulement), scène, duels passés, règles, et un peu de bruit (plus fort quand peu de titres collent). « Refaire » (une playlist du jour repartant des mêmes titres, ou une de Mes playlists) fait nettement reculer les titres des deux versions précédentes (`redo`, `explain.earlier`), et prévient quand plus de 60 % reviennent faute d'autres titres. Depuis 5.34 :
- Les réponses du matin (énergie, texte libre) passent par la même demande que le message d'une playlist (`plan_note`).
- L'énergie demandée se mesure à partir du titre de départ (`seed_energy`).
- Humeurs (`moods`), ambiance (`vibe`) et « pour danser » (`dance`) choisissent les titres. Les négations sont lues (« pas trop doux »).
- Une demande explicite (sans paroles, notoriété, énergie, danse) écarte les titres qui la contredisent dès qu'il en reste assez, sinon un avertissement le dit.
- La scène compte les titres qui répondent à la demande avant d'élargir.
- Courbe d'énergie en arche pour danser, descendante pour une demande douce.
- Le matin, deux titres à plus d'un cran d'énergie d'écart ne partagent pas une playlist.

Depuis 5.35 :
- Une demande explicite n'écarte les titres qui la contredisent que s'il en reste assez pour 80 % de la durée ; sinon la playlist est complétée et ça se dit.
- Hors « Sa scène », les titres qui répondent à la demande (sans paroles, plus calme…) entrent même loin de la scène, au plus près du son.
- « Comme le titre » garde l'énergie près du titre de départ.
- Refaire écarte les trois versions précédentes.
- Seul le genre principal d'un titre de départ suspend une règle.
- La radio a un réglage de notoriété.
- Les titres montrés chaque matin sont gardés (`seeds_shown`) pour être renouvelés les deux jours suivants.

Depuis 5.36 :
- Toute demande passe par les mêmes critères (`clean_note`) : énergie relative ou bornée (`energy_min` / `energy_max`), voix, danse, humeurs, genres, époque, langue, notoriété, « le style passe après ta demande » (`genre_free`). Plus de cas à part (« planant » n'est qu'une demande parmi d'autres).
- Ce qui ne se mesure pas sur un titre devient un thème (« Noël », « faire le sapin ») : l'IA nomme des titres qui y collent, cherchés sur Spotify (`daily/theme.py`, table `theme_tracks`), puis note les candidats de 0 à 3 en un appel léger, seulement quand il y a un thème. La composition recommence avec ces notes : un titre n'est remplacé que par mieux, et le hors-sujet (0) est écarté.
- Petites bibliothèques : la part de tes titres se compte sur ceux qui répondent vraiment à la demande (un titre sans analyse audio compte pour moitié) ; ce qui manque est cherché en ligne avant de composer.
- Découvertes en quatre niveaux : Mes titres, Quelques découvertes, Moitié découvertes, Surtout des découvertes (playlists depuis un titre et radio).
- L'analyse audio passe quatre fois par jour ; la bibliothèque d'un compte encore peu analysé (moins de 70 %) passe en premier.

Depuis 5.37 :
- Un thème décide de ce qui entre de loin : seuls les titres que l'IA juge en plein dedans (2 ou 3), pas tout ce qui est festif dans le genre du titre de départ. Hors sujet et titres pas encore jugés sont écartés ; s'il y a assez de titres en plein dans le thème, les « neutres » aussi. Les titres qui entrent après une recomposition sont notés à leur tour (trois tours au plus). Les notes dépendent de la demande complète, pas seulement du thème.
- Titres d'un thème déjà dans la base commune : repris tels quels (classement IA et analyse audio sont partagés entre comptes), sans recherche Spotify.
- Même chanson chez un même artiste malgré un article ou un pluriel (« Les nains de jardin » / « Nains de jardins ») : une seule fois.
- Dans Spotify, les playlists du jour portent le préfixe « Jour · » (pas dans l'app).

Depuis 5.38 :
- Le thème tient toujours : les titres hors sujet ou non jugés n'entrent pas pour faire la durée (playlist plus courte, on le dit). Avant, s'il manquait des titres dans le thème, le filtre sautait entièrement et laissait passer la moitié de hors sujet.
- Notation du thème par paquets de 30 en parallèle, oubliés renotés une fois (sur 70 titres d'un coup, l'IA en notait 40).
- Titres d'un thème : en plus de la vingtaine nommée par l'IA, jusqu'à 4 titres de chacun de leurs artistes (base commune d'abord, sinon Spotify), notés comme les autres.

Depuis 5.39 :
- Titres d'un thème : l'IA en nomme une quarantaine d'autres dans un appel dédié (en plein dans le thème, au moins 15 artistes, pas de parodie sur le thème), en plus de ceux de la lecture de la demande.
- Les notes du thème sont gardées avec la playlist : un remplaçant (« Pas ici ») doit être en plein dans le thème (ou au moins neutre s'il n'y a plus rien), sinon pas de remplaçant.
- Un remplaçant n'est jamais une autre version d'un morceau déjà dans la playlist.
- Chanson humoristique ou parodique qui parle du thème sans en être : notée 1 au plus.

Depuis 5.40 :
- Titres d'un thème, troisième source : la scène (proches Deezer) des artistes du thème, triée par l'IA (gardés seulement ceux dont la musique est en plein dans le thème : la scène bretonne de Tri Yann et Stivell, pas la variété voisine de Nolwenn Leroy), puis quelques titres de chacun, notés comme les autres.

Depuis 5.41 :
- « Chanté » tenu comme « sans paroles » : les instrumentaux n'entrent pas (composition, remplaçants, radio), sauf s'il ne reste presque rien, et on le dit.

Depuis 5.42 :
- Le titre de départ donne la couleur d'un thème : l'IA note chaque titre sur deux axes séparés, le thème (0–3) et la proximité de style avec le titre de départ (0–2), combinés (en plein dans le thème mais d'un tout autre style → 1). « Musique bretonne de festival » depuis La tribu de Dana : rock celtique festif (Matmatah, Ramoneurs, Merzhin, Soldat Louis), pas du kan ha diskan a cappella. Rien de tel si la demande prime sur le genre (genre_free).
- La liste de titres dédiée et le tri de la scène tiennent aussi compte de ce style.
- Notation : un paquet refusé par le fournisseur d'IA est renoté en petits paquets.

Depuis 5.43 :
- Scène d'un titre (« Sa scène et ses voisines ») : pour décider s'il faut aller chercher des titres, seuls ceux de la scène même (artistes proches, proximité ≥ 0.5) comptent pleinement ; la famille large du sous-genre compte pour un quart. Avant, « alternative rap » (Eminem, NF, Kid Cudi) suffisait à déclarer la scène de Stupeflip pleine, et ses vrais proches (Odezenne, Klub des Loosers, Svinkels) n'étaient jamais cherchés.
- Remplaçant (« Pas ici ») : même limite de scène qu'à la création (la scène, puis la scène voisine) ; avec « Sa scène » ou « et ses voisines », plutôt pas de remplaçant qu'un titre hors scène.

Depuis 5.44 :
- Historique complet (export Spotify) : lu fichier par fichier en tuples compacts (≈ 280 Mo au plus pour 8 ans et 160 000 écoutes, au lieu de plus d'1 Go qui faisait tomber le serveur pendant « Lecture des fichiers »). Plusieurs écoutes à la même seconde (hors ligne, synchronisées d'un coup) sont toutes gardées, distinguées par des millisecondes stables d'un import à l'autre. IP et pays de l'export ne sont jamais stockés.
- Titres écoutés ≥ 3 fois en 18 mois mais inconnus de la base : récupérés par lots de 300 à chaque collecte horaire (`library.fetch_heard_tracks`), puis analysés comme les likes ; un titre que Spotify ne rend pas n'est pas redemandé.
- Statistiques : une écoute de moins de 30 s n'est pas comptée.

Depuis 5.45 :
- Plus de préférences horaires : l'heure, le jour et l'appareil d'écoute ne servent plus (tu écoutes de tout à toute heure, surtout en aléatoire, et tu composes le matin ce que tu écoutes le soir).
- Souvenir d'un titre (`engine/familiar.py`) : chaque écoute de plus de 30 s pèse 0.5^(âge / 1 an). Un titre est « connu » au-delà de 0.9 (une écoute ces deux derniers mois, 2 il y a un an, 4 il y a deux ans) ; en dessous, il peut revenir comme découverte (pool, scène, proches). Oublié mais écouté au moins 3 fois autrefois : « Redécouverte : tu l'écoutais en 2020 ». « Déjà écouté » (catégorie heard) suit ce seuil, plus « 3 écoutes en 18 mois ». Un artiste dont les titres pèsent ensemble 3 ou plus est connu, même sans like ni abonnement.

Depuis 5.46 :
- Une seule chaîne (`daily/pipeline.py`) pour les playlists du jour, depuis un titre et « Refaire » : comprendre le message (IA, sautée sans message) → chercher (`gather` : titres du thème, scène qui manque de titres selon « Sa scène » / « et ses voisines » / « le son d'abord », demande que la scène ne sert pas) → composer → vérifier (`refine` : thème noté par l'IA, découvertes cherchées autour du titre de départ, règles vérifiées par l'IA) → nommer → écrire. Avant, seule la playlist du jour cherchait des découvertes et vérifiait les règles, et elle cherchait toujours « et ses voisines » sans passer la demande au thème.
- Texte du matin et plusieurs playlists : l'IA dit à laquelle il se rapporte (`questions.scope_free_text`). Restreint, il devient le message de ces playlists seulement ; les autres ne le voient pas, et le nom des playlists ne l'utilise que par leur message.
- Titres du matin regroupés seulement s'ils sont aussi de la même scène (proximité ≥ 0.5).
- Proches « ai: » ignorés : l'IA nommait des artistes pour une demande (« musiques bretonnes ») qui étaient rangés comme proches du titre de départ, ici OOMPH! (de son groupe avec Matmatah), et la scène les croyait voisins. Seuls les artistes nommés pour la scène seule sont retenus (« ais: »).

Depuis 5.47 :
- Ordre des priorités d'une playlist : la demande, puis la scène, puis la durée, puis la part de découvertes. Faute de tes titres dans le style (même en « surtout les tiens »), des découvertes du même style complètent la durée (« Pas assez de tes titres dans ce style… »), avant tout assouplissement du style.
- Titres de l'historique inconnus de la base : récupérés d'un coup par la préparation (lancée aussi par « Récupérer l'activité récente »), par lots de 100 enregistrés au fur et à mesure, puis analysés.

Depuis 5.48 :
- Statistiques comptées par la base (GROUP BY), plus en chargeant toutes les écoutes (160 000 avec l'historique : plus de 100 Mo et ~1 s à chaque visite) ; résultat gardé en mémoire tant qu'aucune écoute, proposition ou like n'est arrivé.
- Mémoire (Render, 512 Mo) : un seul catalogue construit à la fois (`_BUILD_LOCK`), deux zones d'allocation au plus pour les 8 threads (`mallopt`), souvenir des titres calculé sur 5 ans au plus.

Depuis 5.49 :
- Toute demande écrite (message d'un titre, texte du matin, Refaire) est vérifiée titre par titre par l'IA (`theme.fit`, 0 à 3), comme un thème : les titres à 0 sont écartés s'il en reste au moins 5, les autres reçoivent un bonus selon leur note (`ask_scores` dans la note d'intention) ; le remplacement d'un titre ignore aussi les titres à 0.
- Partir d'une autre édition d'un titre aimé (single, réédition, compilation) retombe sur l'édition du catalogue (`from_track.same_song`), au lieu de « titre pas encore classé ».
- Banc d'essai `tools/bench/` : rejoue des demandes de référence (`cases.json`) avec le vrai code sur une branche Neon « bench » remise à zéro depuis la production, recherche et découverte Spotify réelles (jeton d'application, écritures de playlists simulées) ; un juge IA note la cohérence demande et scène et liste les intrus, des auditeurs simulés (`personas.json`) donnent leur avis et jusqu'à 3 titres qu'ils auraient voulu entendre, cherchés sur Spotify (introuvable / dans tes likes / déjà en base / nouveau pour l'app) ; durée et part de découvertes mesurées. Lancement : `tools/bench/run.sh [cas…]`, résultats dans `tools/bench/results/` (non versionné) et `history.jsonl`.

Depuis 5.50 :
- Demande écrite : s'il y a de quoi faire la durée avec des titres notés 2 ou 3 par l'IA, les « neutres » (1) sortent aussi (`ask_strong`, comme `theme_strong`). Consigne de l'IA durcie pour les usages (concentration, sommeil…) : ce qui capte l'attention la contredit. Le réglage de voix accompagne le message vérifié.
- Humeur du titre de départ (`mood_clash`) : sans humeur demandée, un titre dont les humeurs contredisent celles du départ (ludique/festif face à introspectif/sombre, agressif face à paisible…) recule.
- Écrans : le catalogue périmé (plus de 10 min, ou après une collecte) est servi tout de suite et reconstruit en arrière-plan ; vérification des playlists supprimées (appel Spotify) et nettoyage des doublons de découvertes faits en arrière-plan.
- Coût IA : jetons enregistrés par jour, type d'appel et modèle (`llm_usage`), prix dans `services/llm.py` (`PRICES`) ; le banc affiche le coût de chaque création.

Depuis 5.51 :
- Homonymes : les titres d'un artiste nommé par l'IA sont pris chez l'artiste Spotify désigné par un titre vérifié ; sans titre vérifié et plusieurs artistes du même nom, aucun. L'artiste Deezer (voisinages, radio d'artiste) est départagé par ses titres phares recoupés avec ceux qu'on lui connaît (`pick_deezer_artist`), sinon aucun.
- Remplacement d'un titre et duels : `edit.checked_replacement`, même vérification que la playlist (la demande est gardée dans sa note, `ask`) : un remplaçant pas encore noté l'est par l'IA, rejeté s'il contredit (3 essais) ; les titres notés 2-3 passent avant les neutres.
- Radio : toute demande écrite (pas seulement un thème) note les titres proches du départ, puis chaque titre choisi pas encore noté ; ce qui contredit est retiré.

Depuis 5.52 :
- Le matin, dès 2 titres cochés, l'écran montre ceux qui partageront une playlist (`POST /api/today/groups`, même `group_sounds` que la génération) ; « Séparer » marque ces titres `apart` : chacun aura sa playlist (« Laisser regrouper » annule).

Depuis 5.53 :
- Les playlists du jour sont composées en « sa scène et ses voisines » (`scene: "near"` sur leur titre de départ), comme depuis un titre et comme la recherche les traitait déjà ; elles l'étaient en « ouvert », reste de l'ancienne séparation des chemins (11 titres de metalcore autour d'OOMPH!). Sans index de scène, ouvert comme avant.
- Pour finir la durée, le remplissage assoupli ne prend plus de titre tout à fait hors scène (proximité < 0,15) quand la scène est tenue ; seul le plancher de titres le permet encore.

Depuis 5.54 :
- Les playlists de l'app sont relues sur Spotify (`daily/playlist_sync.py`) avant toute réécriture (retrait d'un titre, duel gagné par le candidat, Refaire) et à chaque collecte horaire. Un titre ajouté à la main est gardé (`user_added`, « Ajouté par toi dans Spotify »), stocké et analysé s'il est nouveau, et reste à un « Refaire » ; un titre retiré à la main rejoint `removed` et ne revient pas. Une lecture ratée ne conclut jamais à des retraits.

Depuis 5.55 :
- Avec un thème, la demande entière est aussi vérifiée (`ask_scores` en plus de `theme_scores`) : le thème juge « est-ce breton ? », la demande « cultes, années 90 ». Consigne de l'IA : la notoriété porte sur la chanson, une époque nettement hors cadre la contredit.
- « Cultes », « connus » : la popularité Spotify du titre lui-même tranche (`hits` : sous 25, il sort, tenu dès qu'il reste 5 titres ; recul progressif sous 45), là où l'IA ne connaît pas assez une scène.
- Avertissements : ce qu'a tenu « mood » est nommé (époque, langue) au lieu de « plus calmes ».

Depuis 5.56 :
- Époque demandée : ce qu'on écoutait alors (un classique de 1976 encore très écouté dans les années 90 y répond) ; un titre que l'IA juge de l'époque (`ask_scores` ≥ 2) n'est plus écarté ni freiné par sa date de sortie.
- Élargissement de la scène : ne compte comme utilisables que les titres que les vérifications suivantes garderont (demande, notoriété) ; sinon il n'élargissait pas et la playlist sortait courte.
- Vérification de la demande par le modèle solide (`MODEL_DISCOVERY`) : le léger ne connaissait pas assez une scène et variait d'un passage à l'autre.

Depuis 5.57 :
- Mémoire (Render coupait le serveur à 512 Mo) : pendant une création (`data.busy()`), pas de reconstruction du catalogue en arrière-plan ; `invalidate` marque seulement le catalogue périmé ; `reload()` vide l'ancien catalogue sur place puis rend la mémoire (`gc` + `malloc_trim`) avant d'en charger un neuf. Avant, jusqu'à 4 catalogues coexistaient.
- Temps d'écoute répondu le matin : durée visée par playlist = milieu de la fourchette (45 min, 1 h 30, 3 h, 5 h) au lieu d'un facteur sur 80 min.
- Écran de composition : l'étape affichée ne recule plus quand les messages des playlists se croisent.
- Questions du jour : un clic avant leur chargement attend puis les ouvre, sans second clic.

Depuis 5.58 :
- Scène tenue : le cercle de voisins en son est doublé (le filtre de scène écarte déjà ce qui n'en est pas) ; sans index de scène, cercle habituel.
- Indispensable de la scène du titre de départ (proximité ≥ 0.3) : placé dès le seuil ordinaire (`fit_threshold`) au lieu du seuil renforcé.
- Vérification de la demande : pendant les tours, un titre pas encore jugé reste en lice (`ask_open`) et sera noté ; au dernier tour, ce qui n'est pas jugé sort.
- Énergie jamais demandée, même en interne : `plan_note` retire `energy_shift`, `calm`, `energy_min`, `energy_max` (et `clean_note` ne les garde plus). Seule compte la proximité avec le titre de départ, dont l'énergie proche du titre.
- Featurings entre artistes de genres principaux différents : lien de scène faible (0.12, sous tous les seuils) au lieu de 0.85. Une bande originale qui crédite Hans Zimmer avec Lady Gaga mettait Lady Gaga, AURORA, Bastille dans la scène de Hans Zimmer.
- Titre jugé par l'IA sur la demande (`ask_scores`) : son jugement remplace le bonus des humeurs et ambiances tirées des mots (pas compté deux fois ; « planant » → rêveur, paisible écartait « The Line »).
- Plus de réglage d'énergie (question du matin, playlist depuis un titre, radio) : une playlist partie d'un titre est à son image ; « plus calme » se dit en mots.
- Temps d'écoute du matin : des durées visées (45 min, 1 h 30, 2 h, 3 h, 4 h), plus des fourchettes ; libellés jamais réécrits par l'IA.
- Questions du jour : `/api/today?lite=1` sans les titres proposés (seuls à charger toute la bibliothèque, 4 s à froid), chargés ensuite par `?only=suggestions` ; un clic en attente n'ouvre plus les questions si tu as changé d'onglet.

Depuis 5.59 :
- Transfert Neon (offre gratuite plafonnée à 5 Go / mois, dépassée le 2026-12-11 : base coupée, passage en Launch) : `engine/tablecache.py` garde en mémoire les analyses audio (seules les lignes d'`analyzed_at` plus récent sont relues) et les proches d'artistes (relus quand l'empreinte nombre + somme des rangs change). Un rechargement du catalogue passe de ~5,6 Mo à ~0,8 Mo. Désactivé en test.

Depuis 5.60 :
- Mémoire (Render, 512 Mo) : une copie du catalogue pesait ~45-60 Mo et le serveur en tenait jusqu'à trois (copie des écrans, génération, découverte de la collecte). Pendant un travail lourd (`busy`), la copie des écrans est lâchée (relue à la demande) ; la découverte de la collecte attend la collecte suivante si une génération tourne, et se fait elle-même sous `busy` ; empreintes en `array('d')` (0,5 Ko par titre au lieu de 2 Ko) et textes des fiches partagés (`_compact`, ~-25 % par copie).
- « Découvertes likées » : une seule mesure (`stats.liked_thanks_ids`) pour l'historique et les statistiques ; l'historique comptait aussi un titre déjà écouté avant d'être proposé.
- Banc : pic de mémoire réel de chaque création et l'étape où il survient.

Depuis 5.61 :
- Réserve de découvertes par scène (`ingest/reserve.py`) : la réserve (découvertes actives jamais proposées, plus les candidats de la nuit pas encore repris) est comptée par scène (sous-genre → `subgenre_scenes` ; sans classement, scène de l'artiste). La recherche de fond (exploration de la nuit, découverte quotidienne : titres phares, artistes proches, élargissement IA) ne part plus d'un artiste dont la scène a déjà 80 titres en réserve ; garde-fou à 4 000 au total. Restent libres : nouvelles sorties de tes artistes, albums enregistrés, artistes à explorer, et tout ce qu'une demande cherche.
- Onglet « À approfondir » (suggestions d'artistes et d'albums à explorer) retiré de « Mes goûts » : explorer reste un choix fait sur la fiche d'un artiste ou d'un album. Routes `/api/suggestions` et `/api/explore` gardées.

Depuis 5.62 :
- Radio réduite au départ : 8 titres lancés, puis la lecture automatique de Spotify enchaîne. Retirés : suivi toutes les 20 s (`tick`), changements de direction après des passages, demande complétée pendant l'écoute, réglages en cours d'écoute, arrêt, pastille « radio ».
- Lecture sans appareil actif : `radio.play` vise l'appareil où Spotify est ouvert (`/me/player/devices`) quand Spotify répond « aucun appareil actif ».

**Composition** (pas un tri) : remplissage glouton, chaque pas prend le meilleur titre compte tenu de ce qui est déjà choisi :
- cohérence avec le son de la playlist (son ensemble et ses plus proches voisins), même sous-genre, même langue, même époque (au-delà de 8 ans d'écart, recul léger) ;
- plafond par artiste (3 par heure, réglable) et recul progressif : le 2e titre d'un artiste passe facilement, le 4e bien moins, même favori ; artistes déjà présents ailleurs dans la journée ;
- « À explorer » : 3 artistes ou albums à la fois au plus ;
- part d'inconnu (titres d'artistes connus + nouveaux artistes) plafonnée selon le réglage de découverte, dépassée seulement pour atteindre la durée quand tes titres ne suffisent pas ;
- un titre dans 2 playlists du jour au plus, la pénalité croissant à chaque reprise ;
- quotas souples de catégories selon la part de découverte demandée (nouveaux artistes visés : ~6 % en « surtout les tiens », ~16 % en « équilibré », ~29 % en « découvertes ») ;
- titres « à explorer » distillés (3 par jour, sans limite pour une playlist depuis un titre).

Puis ordre (pas deux fois le même artiste à la suite, le titre de départ en tête) et nom (`daily/naming.py`) : l'IA nomme les playlists d'une génération en un appel, d'après leur contenu réel (sous-genres, humeurs, énergie, voix, quelques artistes) et ce que tu as demandé (message, texte du matin), et ne retient un moment d'écoute que s'il est clair (« Metalcore rageur », « Nappes cinématiques »). Si l'IA échoue, nom automatique (famille + moment deviné).

**Moments** : une playlist du matin n'a pas de moment à choisir ; le moment où l'écouter est deviné d'après ses titres (« idéale pour… »). Le texte libre peut décrire plusieurs moments (« focus la journée, sport le soir ») : chacun va à la playlist qui lui va le mieux, ou en crée une de plus. Les fiches gardent une compatibilité par moment, que tu peux corriger.

**Règles** : elles pèsent, jamais elles n'interdisent ; un titre de départ que tu as choisi suspend la règle qu'il contredit pour sa playlist. La vérification IA freine les titres signalés.

**Corrections et remplaçants** (`pick_replacement`) : le remplaçant suit le message et la scène de la playlist, s'éloigne du son et des artistes des titres retirés, et respecte les duels et le plafond de la journée. Une correction à la fois par playlist.

**Duels** : le titre le plus faible de la playlist contre le meilleur candidat absent, présentés dans un ordre aléatoire. Le choix modifie la playlist tout de suite et pèse ensuite sur toute playlist partant du même titre.

## 6. Audio et IA

- **Classification IA** : une fois par titre, dans le vocabulaire fixe, ancrée sur des mesures (genres Deezer, BPM, genres Spotify de l'artiste, extrait des paroles, instrumental confirmé, langue, tags d'auditeurs quand ils existent).
- **Audio** (Essentia, extrait de 30 s) : fait foi pour ce qu'il entend (voix, énergie, danse, tempo) quand l'IA ne connaît pas le titre ou doute ; en désaccord net sur un titre connu, l'énergie prend la moyenne des deux ; la danse passe par des seuils calés sur la répartition de l'IA. L'empreinte sonore, centrée sur ta bibliothèque, porte la ressemblance entre titres. La valence mesurée n'est pas utilisée : elle ne s'accorde que faiblement avec l'IA (corrélation 0,3).
- **À trancher** : désaccords nets (énergie à 2 crans, chanté contre instrumental, dansant contre pas dansant). Chaque réponse est une correction et une étiquette de vérité ; au-delà de 50 réponses, la caractéristique où l'un des deux a nettement plus souvent raison le suit. Une caractéristique déjà tranchée (≥ 15 réponses, écart ≥ 30 points) n'est plus demandée.
- **Priorité** : tes corrections > audio > IA.

## 7. Signaux d'écoute

- **Skips déduits**, jamais destructeurs (ils n'alimentent que la fatigue) : écart entre deux écoutes nettement plus court que le titre ; titre absent entre deux titres d'une playlist Musester écoutée dans l'ordre ; `reason_end = fwdbtn` dans l'historique importé.
- **Fatigue** : exposition récente rapportée à la tolérance du titre (plus haute pour j'adore / incontournable).
- **Écoute depuis une playlist Musester** : signal positif ; l'historique montre jusqu'où chaque playlist a été écoutée. Une découverte n'est « ignorée » que si l'écoute a dépassé sa position ; ignorée 3 fois, elle se repose 45 jours. Proposée mais non likée n'est pas un signal négatif.
- **Historique étendu** (Réglages → Historique complet) : import de l'export Spotify, fusionné sans doublon avec les écoutes collectées.

## 8. Playlists Spotify

- Propriété établie uniquement par `managed_playlists`, jamais par le nom.
- Corrections : chacun garde les siennes (`feature_overrides`, `track_reviews` par personne) ; la fiche d'un titre et la liste des likes signalent seulement qu'une autre personne l'a déjà vérifiée ou corrigée (`others_reviewed`, `others`).
- Jetons : les jetons Spotify sont chiffrés en base (clé tirée de `TOKEN_KEY` ou du secret Spotify du serveur, jamais en base), le jeton de session de l'app n'y est gardé qu'en empreinte ; une tâche (`jobs.user_id`) n'est lisible et annulable que par son propriétaire.
- Supprimer une playlist dans Spotify ne fait que la retirer de ta bibliothèque (l'API la sert toujours) : `daily/gone.py` compare nos playlists à `/me/playlists` à l'ouverture des écrans (toutes les 90 s au plus) et à chaque collecte, et passe les absentes en « gone ».
- « Pas ici » : le titre sort de CETTE playlist et n'y revient pas, même refaite (`explain.removed`) ; rien n'est appris sur lui, il reste proposé ailleurs.
- Playlists du jour : un nombre fixe d'emplacements (`slots`, 5), renommés et remplis chaque jour, vidés (« Musester · libre ») quand ils ne servent pas ; une playlist supprimée à la main est recréée.
- « Mes playlists » (`kept`) et la radio ont leurs propres playlists, hors emplacements.

## 9. IA : rôles et coût

| Usage | Modèle | Coût |
|---|---|---|
| Classer un titre (une fois) | `gpt-6.1-terra` | ~1 $ pour 1 500 titres |
| Rattacher les nouveaux sous-genres à une scène | `gpt-6.1-terra` | négligeable |
| Nommer une scène inconnue, artistes passerelles | `gpt-6.1-terra` | négligeable |
| Questions du matin, texte libre, messages, règles | `gpt-6-luna` | < 0,1 centime par appel |

Au rythme de l'exploration (100 à 170 nouveaux titres par jour), 2 à 4 $ par mois. L'IA ne décide jamais d'une playlist : elle classe et traduit.

## 10. Contraintes des services

- **Spotify** (Development Mode) : recherche, likes, tops, écoutes récentes (50 dernières, d'où la collecte horaire), playlists. Plus de recommandations ni d'artistes similaires ni d'audio-features : remplacés par Deezer, l'IA et Essentia.
- **Deezer** : refuse les appels venant de Render (IP de datacenter) ; tout ce qui en dépend tourne la nuit sur GitHub Actions. Depuis le serveur, `scene_fill` passe par la base et la recherche Spotify.
- **Last.fm** : API devenue payante ; seuls les tags récupérés autrefois restent.
- **Neon** (gratuit, ~0,5 Go) : 18 Mo aujourd'hui, environ 12 Ko par titre ; le ménage automatique garde la base bien en dessous. Le pool de connexions vérifie une connexion restée inactive avant de la rendre (le compute se met en veille).
- **Réponses de l'API** : `Cache-Control: no-store` ; catalogue en cache 10 min, invalidé après chaque correction.

## 11. Réglages par défaut

| Sujet | Défaut | Où |
|---|---|---|
| Playlists du matin | 4 au plus, 5 emplacements | `max_playlists`, `slots` |
| Longueur | La durée demandée est l'objectif (plus de nombre minimal de titres) ; plancher de 15 titres au plus, proportionnel à la durée, seulement si trop peu de titres collent ; avertissement sous 90 % de la durée | `min_minutes`, `min_tracks_floor` |
| Mes playlists | 90 min, scène proche, découverte équilibrée | `daily/from_track.py` |
| Plafond par artiste | 3 par heure | `artist.per_hour` |
| Vagues de likes | trou 3 j, étendue 21 j, demi-vie 45 j | `waves` |
| Titres à explorer | 3 par jour | `deepen_per_day` |
| Repos des découvertes ignorées | 3 fois dépassées → 45 j | `ingest/discovery.py` |
| Audio | voix / énergie / danse / tempo quand l'IA doute ; calibration à 50 réponses | `audio` |
