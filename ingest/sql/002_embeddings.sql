-- Coriot_IA · RAG · columna de embeddings (fase 3, 2026-11-23)
-- Modelo: qwen3-embedding:0.6b (Ollama), 1024 dimensiones. Índice HNSW con distancia coseno.
\set ON_ERROR_STOP on
BEGIN;
ALTER TABLE fragmentos ADD COLUMN IF NOT EXISTS embedding vector(1024) NOT NULL;
CREATE INDEX IF NOT EXISTS fragmentos_embedding_hnsw
  ON fragmentos USING hnsw (embedding vector_cosine_ops);
COMMIT;
