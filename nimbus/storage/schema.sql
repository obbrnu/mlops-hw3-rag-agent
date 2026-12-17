\getenv embedding_dim EMBEDDING_DIM

CREATE TABLE IF NOT EXISTS domain.accounts (
    tenant_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    plan TEXT NOT NULL,
    region TEXT NOT NULL,
    storage_used_gib INTEGER NOT NULL,
    storage_limit_gib INTEGER NOT NULL
);


CREATE TABLE IF NOT EXISTS domain.identities (
    user_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES domain.accounts(tenant_id),
    role TEXT NOT NULL
);


CREATE TABLE IF NOT EXISTS domain.service_statuses (
    service_id TEXT NOT NULL,
    region TEXT NOT NULL,
    status TEXT NOT NULL,
    incident_id TEXT,
    description TEXT NOT NULL,
    PRIMARY KEY (service_id, region)
);


CREATE TABLE IF NOT EXISTS domain.tickets (
    ticket_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES domain.identities(user_id),
    service_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    description TEXT NOT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL
);


ALTER TABLE domain.tickets
ADD COLUMN IF NOT EXISTS proposal_id UUID;


CREATE UNIQUE INDEX IF NOT EXISTS tickets_user_proposal_idx
ON domain.tickets (user_id, proposal_id);


CREATE TABLE IF NOT EXISTS agent.knowledge_chunks (
    document_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    chunk_id INTEGER NOT NULL,

    title TEXT NOT NULL,
    chunk_text TEXT NOT NULL,
    start_char INTEGER NOT NULL,
    end_char INTEGER NOT NULL,

    scope TEXT NOT NULL CHECK (scope = 'public'),
    status TEXT NOT NULL CHECK (status = 'current'),
    source_kind TEXT NOT NULL,

    embedding_model TEXT NOT NULL,
    embedding VECTOR(:embedding_dim) NOT NULL,

    PRIMARY KEY (document_id, version, chunk_id)
);


CREATE TABLE IF NOT EXISTS agent.ticket_proposals (
    proposal_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,

    service_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    description TEXT NOT NULL,
    priority TEXT NOT NULL,

    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'confirmed', 'created', 'superseded')),

    idempotency_key TEXT,
    ticket_id TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    UNIQUE (user_id, idempotency_key)
);


CREATE UNIQUE INDEX IF NOT EXISTS ticket_proposals_pending_idx
ON agent.ticket_proposals (user_id, session_id)
WHERE status = 'pending';


CREATE TABLE IF NOT EXISTS agent.memories (
    memory_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    user_id TEXT NOT NULL,
    memory_key TEXT NOT NULL,
    value TEXT NOT NULL,

    embedding_model TEXT NOT NULL,
    embedding VECTOR(:embedding_dim) NOT NULL,

    UNIQUE (user_id, memory_key)
);


CREATE TABLE IF NOT EXISTS agent.sessions (
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),

    PRIMARY KEY (user_id, session_id)
);


CREATE TABLE IF NOT EXISTS agent.requests (
    request_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,

    question TEXT NOT NULL,
    answer TEXT,

    status TEXT NOT NULL DEFAULT 'running'
        CHECK (status IN ('running', 'completed', 'failed', 'cancelled', 'timed_out')),

    error_code TEXT,

    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    deadline_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,

    FOREIGN KEY (user_id, session_id)
        REFERENCES agent.sessions(user_id, session_id)
        ON DELETE CASCADE,

    CHECK (
        (status = 'completed' AND answer IS NOT NULL AND btrim(answer) <> '')
        OR (status <> 'completed' AND answer IS NULL)
    ),

    CHECK ((status = 'running') = (finished_at IS NULL))
);


CREATE UNIQUE INDEX IF NOT EXISTS requests_running_idx
ON agent.requests (user_id, session_id)
WHERE status = 'running';


CREATE INDEX IF NOT EXISTS requests_history_idx
ON agent.requests (user_id, session_id, started_at DESC)
WHERE status = 'completed';

ALTER TABLE agent.requests
ADD COLUMN IF NOT EXISTS memory_ids UUID[];