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