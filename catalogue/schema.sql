-- Adiiva fun-facts catalogue schema (Part 2)
-- Run once against DATABASE_URL_DIRECT (not the pooled connection) via scripts/migrate.py

CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;

-- One row per distinct "sense" of a topic (e.g. "Mercury" the planet vs the Roman god
-- vs the element are three separate topic rows, disambiguated by canonical_name).
CREATE TABLE IF NOT EXISTS topics (
    topic_id        BIGSERIAL PRIMARY KEY,
    canonical_name  TEXT NOT NULL,              -- e.g. "Mercury (planet)"
    normalized_name TEXT NOT NULL,               -- lowercased, trimmed, for exact match
    wikipedia_qid   TEXT,                        -- wikidata QID if resolved, else NULL
    wikipedia_title TEXT,                        -- the exact Wikipedia page title used
    popularity      BIGINT NOT NULL DEFAULT 0,    -- served-count, used to rank disambiguation default
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_topics_normalized ON topics USING gin (normalized_name gin_trgm_ops);

-- Everyday names that resolve to a topic: plurals, synonyms ("cow" -> cattle),
-- misspellings, bare literal names that are ambiguous across multiple topic_ids.
CREATE TABLE IF NOT EXISTS topic_aliases (
    alias_id        BIGSERIAL PRIMARY KEY,
    topic_id        BIGINT NOT NULL REFERENCES topics(topic_id) ON DELETE CASCADE,
    alias_text      TEXT NOT NULL,
    alias_normalized TEXT NOT NULL,
    source          TEXT NOT NULL DEFAULT 'auto',  -- 'auto' | 'seed' | 'plural' | 'misspelling'
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_aliases_normalized ON topic_aliases USING gin (alias_normalized gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_aliases_topic ON topic_aliases (topic_id);

CREATE TABLE IF NOT EXISTS facts (
    fact_id             BIGSERIAL PRIMARY KEY,
    topic_id            BIGINT NOT NULL REFERENCES topics(topic_id) ON DELETE CASCADE,
    text                TEXT NOT NULL,
    char_len            INT NOT NULL,
    status              TEXT NOT NULL DEFAULT 'active',  -- 'active' | 'pulled'
    rank_score          DOUBLE PRECISION NOT NULL DEFAULT 0,  -- verifier confidence / fun score, best-first ordering
    age_band_min        INT NOT NULL DEFAULT 6,
    age_band_max        INT NOT NULL DEFAULT 12,
    safety_sensitivity  TEXT[] NOT NULL DEFAULT '{}',  -- graded tags e.g. {'danger','death'} for strictness filter beyond baseline Safe
    evidence_source_url TEXT,
    evidence_snippet    TEXT,
    check_results       JSONB NOT NULL,   -- per-check {pass: bool, reason: str} for all 7 checks
    model_generated     TEXT NOT NULL,
    model_verified      TEXT NOT NULL,
    cost_usd            NUMERIC(10,6) NOT NULL DEFAULT 0,
    pipeline_run_id     TEXT,
    embedding           vector(384),      -- sentence-transformers all-MiniLM-L6-v2 dim, used for New/dedup check
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    pulled_at           TIMESTAMPTZ,
    pulled_reason       TEXT
);
CREATE INDEX IF NOT EXISTS idx_facts_topic_active ON facts (topic_id, status, rank_score DESC);
CREATE INDEX IF NOT EXISTS idx_facts_embedding ON facts USING hnsw (embedding vector_cosine_ops);

-- Never serve the same fact twice to the same reader.
CREATE TABLE IF NOT EXISTS reader_fact_history (
    reader_id   TEXT NOT NULL,
    fact_id     BIGINT NOT NULL REFERENCES facts(fact_id) ON DELETE CASCADE,
    served_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (reader_id, fact_id)
);
CREATE INDEX IF NOT EXISTS idx_reader_history_reader ON reader_fact_history (reader_id);

-- Audit trail: fact creation, pulls, flags -- "why" is always recorded.
CREATE TABLE IF NOT EXISTS audit_log (
    event_id    BIGSERIAL PRIMARY KEY,
    fact_id     BIGINT REFERENCES facts(fact_id) ON DELETE CASCADE,
    event_type  TEXT NOT NULL,   -- 'created' | 'pulled' | 'flagged'
    reason      TEXT,
    actor       TEXT NOT NULL DEFAULT 'pipeline',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_audit_fact ON audit_log (fact_id);

-- Topics requested by a fetch with zero facts, queued for async backfill by Part 1.
CREATE TABLE IF NOT EXISTS backfill_queue (
    queue_id      BIGSERIAL PRIMARY KEY,
    topic_text    TEXT NOT NULL,
    requested_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_backfill_unprocessed ON backfill_queue (processed_at) WHERE processed_at IS NULL;

-- Part 1 rerun-comparability cache, so reruns stay identical across deploys/restarts.
CREATE TABLE IF NOT EXISTS pipeline_cache (
    cache_key   TEXT PRIMARY KEY,
    payload     JSONB NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
