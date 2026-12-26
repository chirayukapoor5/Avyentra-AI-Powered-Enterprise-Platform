CREATE SCHEMA avyentra_vector;
CREATE TABLE avyentra_vector.document (
    tenant text NOT NULL,
    document text NOT NULL,
    version integer NOT NULL CHECK (version > 0),
    scope text NOT NULL CHECK (scope IN ('all', 'editor', 'admin')),
    restricted boolean NOT NULL,
    users text[] NOT NULL,
    groups text[] NOT NULL,
    PRIMARY KEY (tenant, document)
);
CREATE TABLE avyentra_vector.passage (
    tenant text NOT NULL,
    document text NOT NULL,
    position integer NOT NULL CHECK (position > 0),
    embedding vector(384) NOT NULL,
    PRIMARY KEY (tenant, document, position),
    FOREIGN KEY (tenant, document) REFERENCES avyentra_vector.document ON DELETE CASCADE
);
CREATE INDEX passage_embedding ON avyentra_vector.passage USING hnsw (embedding vector_cosine_ops);
