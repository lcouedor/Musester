"""Schéma de la base — créé/migré automatiquement au démarrage (SQLite comme
Postgres), donc aucune étape manuelle côté Neon.

Séparation des données (cf. brief §20.3) :
- Données Spotify brutes : tracks, artists, albums, library, saved_albums,
  followed_artists, top_items, plays.
- Enrichissements externes (partagés entre utilisateurs) : track_enrich
  (Deezer : BPM/gain/rang/genres, + paroles lrclib), track_ai (classification IA).
- Corrections humaines : feature_overrides, priorities.
- Calculs / décisions : generations, managed_playlists, proposals,
  discovery, settings, user_state.
"""
import logging

from db import db_conn, DATABASE_URL

logger = logging.getLogger(__name__)

TABLES = [
    # --- auth (table historique, conservée telle quelle + colonne scope) ---
    """CREATE TABLE IF NOT EXISTS tokens (
        user_id       TEXT PRIMARY KEY,
        access_token  TEXT NOT NULL,
        refresh_token TEXT NOT NULL,
        expires_at    INTEGER NOT NULL,
        session_token TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS jobs (
        id         TEXT PRIMARY KEY,
        status     TEXT NOT NULL,
        message    TEXT,
        progress   TEXT,
        result     TEXT,
        error      TEXT,
        cancelled  INTEGER NOT NULL DEFAULT 0,
        updated_at REAL NOT NULL
    )""",
    # --- catalogue Spotify (partagé) ---
    """CREATE TABLE IF NOT EXISTS tracks (
        id           TEXT PRIMARY KEY,
        name         TEXT NOT NULL,
        artist_ids   TEXT NOT NULL,
        artist_names TEXT NOT NULL,
        album_id     TEXT,
        album_name   TEXT,
        album_type   TEXT,
        release_date TEXT,
        duration_ms  INTEGER,
        explicit     INTEGER,
        isrc         TEXT,
        popularity   INTEGER,
        track_number INTEGER,
        cover_url    TEXT,
        updated_at   TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS artists (
        id         TEXT PRIMARY KEY,
        name       TEXT NOT NULL,
        genres     TEXT,
        image_url  TEXT,
        deezer_id  TEXT,
        nb_fan     INTEGER,
        fetched_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS albums (
        id           TEXT PRIMARY KEY,
        name         TEXT NOT NULL,
        artist_ids   TEXT,
        artist_names TEXT,
        album_type   TEXT,
        release_date TEXT,
        total_tracks INTEGER,
        cover_url    TEXT,
        tracks_fetched INTEGER DEFAULT 0
    )""",
    # --- bibliothèque utilisateur ---
    """CREATE TABLE IF NOT EXISTS library (
        user_id    TEXT NOT NULL,
        track_id   TEXT NOT NULL,
        added_at   TEXT NOT NULL,
        removed_at TEXT,
        PRIMARY KEY (user_id, track_id)
    )""",
    """CREATE TABLE IF NOT EXISTS saved_albums (
        user_id  TEXT NOT NULL,
        album_id TEXT NOT NULL,
        added_at TEXT,
        PRIMARY KEY (user_id, album_id)
    )""",
    """CREATE TABLE IF NOT EXISTS followed_artists (
        user_id   TEXT NOT NULL,
        artist_id TEXT NOT NULL,
        PRIMARY KEY (user_id, artist_id)
    )""",
    """CREATE TABLE IF NOT EXISTS top_items (
        user_id TEXT NOT NULL,
        kind    TEXT NOT NULL,
        term    TEXT NOT NULL,
        item_id TEXT NOT NULL,
        rank    INTEGER NOT NULL,
        fetched_at TEXT NOT NULL,
        PRIMARY KEY (user_id, kind, term, item_id)
    )""",
    # Écoutes remontées par Recently Played. Dédup par (user, played_at) :
    # deux écoutes ne peuvent pas démarrer à la même milliseconde.
    """CREATE TABLE IF NOT EXISTS plays (
        user_id     TEXT NOT NULL,
        played_at   TEXT NOT NULL,
        track_id    TEXT NOT NULL,
        context_uri TEXT,
        PRIMARY KEY (user_id, played_at)
    )""",
    # --- enrichissements (partagés entre utilisateurs) ---
    """CREATE TABLE IF NOT EXISTS track_enrich (
        track_id     TEXT PRIMARY KEY,
        deezer_id    TEXT,
        deezer_artist_id TEXT,
        genres       TEXT,
        rank         INTEGER,
        bpm          REAL,
        gain         REAL,
        lyrics       TEXT,
        language     TEXT,
        instrumental INTEGER,
        fetched_at   TEXT NOT NULL
    )""",
    # Classification IA brute : un JSON par morceau, jamais modifié par
    # l'humain (les corrections vivent dans feature_overrides).
    """CREATE TABLE IF NOT EXISTS track_ai (
        track_id      TEXT PRIMARY KEY,
        data          TEXT NOT NULL,
        model         TEXT,
        version       INTEGER,
        classified_at TEXT NOT NULL
    )""",
    # --- corrections / préférences humaines ---
    """CREATE TABLE IF NOT EXISTS feature_overrides (
        user_id    TEXT NOT NULL,
        track_id   TEXT NOT NULL,
        feature    TEXT NOT NULL,
        value      TEXT NOT NULL,
        source     TEXT NOT NULL,
        confidence REAL NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (user_id, track_id, feature)
    )""",
    """CREATE TABLE IF NOT EXISTS priorities (
        user_id    TEXT NOT NULL,
        scope      TEXT NOT NULL,
        item_id    TEXT NOT NULL,
        status     TEXT NOT NULL,
        label      TEXT,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (user_id, scope, item_id)
    )""",
    """CREATE TABLE IF NOT EXISTS settings (
        user_id TEXT NOT NULL,
        key     TEXT NOT NULL,
        value   TEXT NOT NULL,
        PRIMARY KEY (user_id, key)
    )""",
    """CREATE TABLE IF NOT EXISTS user_state (
        user_id TEXT NOT NULL,
        key     TEXT NOT NULL,
        value   TEXT,
        PRIMARY KEY (user_id, key)
    )""",
    # --- découverte ---
    """CREATE TABLE IF NOT EXISTS discovery (
        user_id   TEXT NOT NULL,
        track_id  TEXT NOT NULL,
        source    TEXT NOT NULL,
        reason    TEXT,
        seed      TEXT,
        quality   REAL,
        status    TEXT NOT NULL DEFAULT 'active',
        status_at TEXT,
        added_at  TEXT NOT NULL,
        PRIMARY KEY (user_id, track_id)
    )""",
    # --- générations quotidiennes ---
    """CREATE TABLE IF NOT EXISTS generations (
        id         TEXT PRIMARY KEY,
        user_id    TEXT NOT NULL,
        day        TEXT NOT NULL,
        mode       TEXT NOT NULL,
        answers    TEXT,
        intent     TEXT,
        status     TEXT NOT NULL,
        summary    TEXT,
        attempt    INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS managed_playlists (
        spotify_id    TEXT PRIMARY KEY,
        user_id       TEXT NOT NULL,
        day           TEXT NOT NULL,
        context       TEXT NOT NULL,
        name          TEXT NOT NULL,
        status        TEXT NOT NULL,
        generation_id TEXT,
        regen_count   INTEGER NOT NULL DEFAULT 0,
        duration_ms   INTEGER,
        track_ids     TEXT,
        explain       TEXT,
        sync_status   TEXT,
        created_at    TEXT NOT NULL,
        updated_at    TEXT NOT NULL,
        deleted_at    TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS proposals (
        user_id     TEXT NOT NULL,
        playlist_id TEXT NOT NULL,
        track_id    TEXT NOT NULL,
        day         TEXT NOT NULL,
        proposed_at TEXT NOT NULL,
        category    TEXT,
        PRIMARY KEY (user_id, playlist_id, track_id, day)
    )""",
    # Skips observés en direct (mode radio) : nourrissent la fatigue
    """CREATE TABLE IF NOT EXISTS skips (
        user_id   TEXT NOT NULL,
        track_id  TEXT NOT NULL,
        at        TEXT NOT NULL,
        listened_ms INTEGER,
        source    TEXT,
        PRIMARY KEY (user_id, track_id, at)
    )""",
    # Analyse audio (Essentia, hors serveur) : probabilités brutes des modèles
    # + empreinte sonore réduite (64 dims). Commune à tous les utilisateurs.
    # status : ok | nopreview | error (nouvel essai plus tard).
    """CREATE TABLE IF NOT EXISTS audio_analysis (
        track_id    TEXT PRIMARY KEY,
        status      TEXT NOT NULL,
        source      TEXT,
        source_id   TEXT,
        preview_url TEXT,
        features    TEXT,
        embedding   TEXT,
        model       TEXT,
        analyzed_at TEXT NOT NULL
    )""",
    # Tes arbitrages IA ↔ audio : correction ET étiquette de vérité (calibration)
    """CREATE TABLE IF NOT EXISTS arbitrations (
        user_id     TEXT NOT NULL,
        track_id    TEXT NOT NULL,
        feature     TEXT NOT NULL,
        ai_value    TEXT,
        audio_value TEXT,
        choice      TEXT NOT NULL,
        value       TEXT,
        decided_at  TEXT NOT NULL,
        PRIMARY KEY (user_id, track_id, feature)
    )""",
    # Exploration de proche en proche (5.18) : la nuit, GitHub Actions marche
    # dans les radios d'artistes Deezer (bloqué depuis le serveur) et note des
    # candidats ; le serveur les retrouve ensuite sur Spotify et les ajoute au
    # pool de découvertes (classés par l'IA, analysés la nuit suivante).
    # status : new | added | skip
    """CREATE TABLE IF NOT EXISTS crawl_candidates (
        user_id     TEXT NOT NULL,
        dz_id       TEXT NOT NULL,
        artist      TEXT NOT NULL,
        dz_artist   TEXT,
        title       TEXT NOT NULL,
        isrc        TEXT,
        anchor      TEXT,
        hop         INTEGER,
        status      TEXT NOT NULL,
        track_id    TEXT,
        created_at  TEXT NOT NULL,
        resolved_at TEXT,
        PRIMARY KEY (user_id, dz_id)
    )""",
    # Scènes (5.21) : artistes proches selon Deezer (ceux qu'écoutent les
    # mêmes gens), récupérés la nuit sur GitHub ; et chaque sous-genre de
    # l'IA rattaché à une scène, avec les scènes voisines.
    """CREATE TABLE IF NOT EXISTS artist_related (
        artist_id  TEXT NOT NULL,
        rel_dz     TEXT NOT NULL,
        rel_name   TEXT NOT NULL,
        rel_norm   TEXT NOT NULL,
        rank       INTEGER,
        nb_fan     INTEGER,
        PRIMARY KEY (artist_id, rel_dz)
    )""",
    # Duels « lequel va mieux ici ? » (5.22) : le gagnant et le perdant, pour
    # une playlist partie de tel titre ; retenus pour les suivantes
    """CREATE TABLE IF NOT EXISTS duels (
        user_id     TEXT NOT NULL,
        playlist_id TEXT NOT NULL,
        seed_id     TEXT,
        winner      TEXT NOT NULL,
        loser       TEXT NOT NULL,
        decided_at  TEXT NOT NULL,
        PRIMARY KEY (user_id, playlist_id, winner, loser)
    )""",
    """CREATE TABLE IF NOT EXISTS subgenre_scenes (
        subgenre   TEXT PRIMARY KEY,
        scene      TEXT NOT NULL,
        near       TEXT,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS daily_questions (
        user_id    TEXT NOT NULL,
        day        TEXT NOT NULL,
        data       TEXT NOT NULL,
        PRIMARY KEY (user_id, day)
    )""",
    # Fiches que l'utilisateur a vérifiées / corrigées à la main
    """CREATE TABLE IF NOT EXISTS track_reviews (
        user_id     TEXT NOT NULL,
        track_id    TEXT NOT NULL,
        reviewed_at TEXT NOT NULL,
        PRIMARY KEY (user_id, track_id)
    )""",
    # Playlists permanentes créées à partir d'une demande libre
    """CREATE TABLE IF NOT EXISTS permanent_playlists (
        id          TEXT PRIMARY KEY,
        user_id     TEXT NOT NULL,
        spotify_id  TEXT,
        name        TEXT NOT NULL,
        prompt      TEXT NOT NULL,
        criteria    TEXT,
        track_ids   TEXT,
        excluded    TEXT,
        auto_update INTEGER NOT NULL DEFAULT 1,
        status      TEXT NOT NULL DEFAULT 'active',
        summary     TEXT,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    )""",
]

INDEXES = [
    "CREATE INDEX IF NOT EXISTS idx_plays_user_track ON plays (user_id, track_id)",
    "CREATE INDEX IF NOT EXISTS idx_proposals_user_track ON proposals (user_id, track_id)",
    "CREATE INDEX IF NOT EXISTS idx_managed_user_day ON managed_playlists (user_id, day)",
    "CREATE INDEX IF NOT EXISTS idx_generations_user_day ON generations (user_id, day)",
]

# Colonnes ajoutées après coup à des tables qui existent déjà en prod.
COLUMNS = [
    ("tokens", "scope", "TEXT"),
    # Écoutes détaillées (historique étendu importé ; l'API ne les donne pas)
    ("plays", "ms_played", "INTEGER"),
    ("plays", "skipped", "INTEGER"),
    ("plays", "reason_start", "TEXT"),
    ("plays", "reason_end", "TEXT"),
    ("plays", "shuffle", "INTEGER"),
    ("plays", "platform", "TEXT"),
    ("plays", "source", "TEXT"),          # 'api' (défaut) ou 'export'
    # Position du titre dans la playlist proposée (pour savoir s'il a été atteint)
    ("proposals", "position", "INTEGER"),
    # Contexte de la playlist proposée (moment de la journée où tu l'écoutes)
    ("proposals", "context", "TEXT"),
    ("artists", "related_at", "TEXT"),
]


def init_schema():
    with db_conn() as conn:
        for sql in TABLES:
            conn.execute(sql)
        for sql in INDEXES:
            conn.execute(sql)
    for table, col, typ in COLUMNS:
        try:
            with db_conn() as conn:
                if DATABASE_URL:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {typ}")
                else:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        except Exception:
            pass  # colonne déjà présente (SQLite)
    _migrate_proposals_pk()
    logger.info("Schéma prêt")


def _migrate_proposals_pk():
    """5.4 : les playlists sont des emplacements réutilisés chaque jour → la
    clé des propositions inclut le jour (sinon un titre reproposé dans le
    même emplacement effacerait l'historique de la première fois)."""
    try:
        with db_conn() as conn:
            if DATABASE_URL:
                cols = [r["attname"] for r in conn.execute("""
                    SELECT a.attname FROM pg_index i
                    JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey)
                    WHERE i.indrelid = 'proposals'::regclass AND i.indisprimary""").fetchall()]
                if "day" not in cols:
                    conn.execute("ALTER TABLE proposals DROP CONSTRAINT proposals_pkey")
                    conn.execute("ALTER TABLE proposals ADD PRIMARY KEY (user_id, playlist_id, track_id, day)")
                    logger.info("proposals: clé primaire migrée (avec le jour)")
            else:
                info = conn.execute("PRAGMA table_info(proposals)").fetchall()
                if not any(r["name"] == "day" and r["pk"] for r in info):
                    conn.execute("ALTER TABLE proposals RENAME TO proposals_old")
                    conn.execute(next(t for t in TABLES if "TABLE IF NOT EXISTS proposals" in t))
                    old = [r["name"] for r in info]
                    for table, col, typ in COLUMNS:
                        if table == "proposals":
                            conn.execute(f"ALTER TABLE proposals ADD COLUMN {col} {typ}")
                    cols = ", ".join(old)
                    conn.execute(f"INSERT INTO proposals ({cols}) SELECT {cols} FROM proposals_old")
                    conn.execute("DROP TABLE proposals_old")
                    conn.execute(INDEXES[1])
    except Exception:
        logger.exception("migration proposals ignorée")
