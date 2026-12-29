CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS app_meta (
    key   text PRIMARY KEY,
    value text NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    filename    text NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('pdf', 'markdown', 'text')),
    sha256      text NOT NULL UNIQUE,
    size_bytes  integer NOT NULL,
    page_count  integer NOT NULL,
    chunk_count integer NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- Full page text is kept so a cited passage can be shown in its surroundings.
CREATE TABLE IF NOT EXISTS pages (
    document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    page_number integer NOT NULL,
    content     text NOT NULL,
    PRIMARY KEY (document_id, page_number)
);

-- start_char and end_char locate the chunk inside its page:
-- pages.content[start_char:end_char] = chunks.content
CREATE TABLE IF NOT EXISTS chunks (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL,
    page_number integer NOT NULL,
    start_char  integer NOT NULL,
    end_char    integer NOT NULL,
    content     text NOT NULL,
    embedding   vector({embedding_dim}) NOT NULL,
    search_text tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    FOREIGN KEY (document_id, page_number)
        REFERENCES pages (document_id, page_number) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS chunks_page_idx ON chunks (document_id, page_number);
CREATE INDEX IF NOT EXISTS chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_search_text_idx ON chunks USING gin (search_text);
