-- Derived index only. Historical documents and their version numbers stay immutable.
CREATE TABLE memory_card_search (
    card_id UUID PRIMARY KEY REFERENCES memory_cards(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    embedding_model TEXT NOT NULL,
    embedding VECTOR,
    embedding_dimensions INTEGER,
    retry_at TIMESTAMPTZ
);
