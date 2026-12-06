PRAGMA foreign_keys = ON;

BEGIN IMMEDIATE;

CREATE TABLE IF NOT EXISTS knowledge_sources (
    id TEXT NOT NULL PRIMARY KEY CHECK (length(trim(id)) > 0),
    title TEXT NOT NULL CHECK (length(trim(title)) > 0),
    url TEXT NOT NULL CHECK (url LIKE 'https://docs.smartmonitor.ru/docs/%'),
    excerpt TEXT NOT NULL CHECK (length(trim(excerpt)) > 0)
) STRICT;

CREATE TABLE IF NOT EXISTS analyses (
    id TEXT NOT NULL PRIMARY KEY CHECK (length(trim(id)) > 0),
    ticket_text TEXT NOT NULL CHECK (length(ticket_text) <= 4000 AND length(trim(ticket_text)) > 0),
    category TEXT NOT NULL CHECK (category IN ('search', 'dashboards', 'out_of_scope')),
    outcome TEXT NOT NULL CHECK (outcome IN ('draft_reply', 'escalate', 'manual_review')),
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    source_id TEXT REFERENCES knowledge_sources (id),
    draft TEXT CHECK (draft IS NULL OR length(trim(draft)) > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (category <> 'out_of_scope' OR outcome = 'escalate'),
    CHECK (
        (outcome = 'draft_reply' AND source_id IS NOT NULL AND draft IS NOT NULL)
        OR (outcome = 'escalate' AND source_id IS NULL AND draft IS NULL)
        OR (outcome = 'manual_review' AND source_id IS NOT NULL AND draft IS NULL)
    )
) STRICT;

CREATE INDEX IF NOT EXISTS analyses_source_idx ON analyses (source_id);

CREATE TABLE IF NOT EXISTS decisions (
    analysis_id TEXT NOT NULL PRIMARY KEY REFERENCES analyses (id),
    note TEXT NOT NULL CHECK (length(note) <= 4000 AND length(trim(note)) > 0),
    confirmed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
) STRICT;

CREATE INDEX IF NOT EXISTS decisions_confirmed_at_idx ON decisions (confirmed_at DESC, analysis_id DESC);

CREATE VIEW IF NOT EXISTS queue_entries AS
SELECT
    decisions.analysis_id,
    analyses.ticket_text,
    analyses.category,
    analyses.outcome,
    CASE analyses.outcome
        WHEN 'draft_reply' THEN 'first_line'
        WHEN 'escalate' THEN 'specialist'
        WHEN 'manual_review' THEN 'manual_review'
    END AS queue,
    decisions.note,
    decisions.confirmed_at,
    analyses.source_id,
    knowledge_sources.title AS source_title,
    knowledge_sources.url AS source_url
FROM decisions
JOIN analyses ON analyses.id = decisions.analysis_id
LEFT JOIN knowledge_sources ON knowledge_sources.id = analyses.source_id;

COMMIT;
