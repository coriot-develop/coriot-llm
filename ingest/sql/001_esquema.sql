-- Coriot_IA · RAG · esquema inicial (fase 2, 2026-11-23)
-- Se ejecuta como postgres en la base coriot_rag. Requiere la variable :rag_app_pass.
-- La columna embedding y su índice HNSW se añaden en 002 (fase 3), cuando se conozca la dimensión.
\set ON_ERROR_STOP on
BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;

-- Usuario de la aplicación (API e ingesta)
SELECT NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_app') AS crear_rol \gset
\if :crear_rol
CREATE ROLE rag_app LOGIN;
\endif
ALTER ROLE rag_app WITH LOGIN PASSWORD :'rag_app_pass';

-- Documentos: una fila por archivo (y por versión)
CREATE TABLE IF NOT EXISTS documentos (
  id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  titulo              text NOT NULL,
  autores             text,
  anio                int CHECK (anio BETWEEN 1900 AND 2100),
  tipo                text,
  proyecto            text,
  coleccion           text NOT NULL DEFAULT 'documentos',
  idioma              text NOT NULL CHECK (idioma IN ('es', 'en')),
  ruta_archivo        text NOT NULL,
  hash_sha256         text NOT NULL UNIQUE CHECK (hash_sha256 ~ '^[0-9a-f]{64}$'),
  paginas             int CHECK (paginas > 0),
  subido_por          text NOT NULL,
  fecha_subida        timestamptz NOT NULL DEFAULT now(),
  version             int NOT NULL DEFAULT 1 CHECK (version >= 1),
  vigente             boolean NOT NULL DEFAULT true,
  documento_padre_id  bigint REFERENCES documentos (id),
  nivel_acceso        text NOT NULL DEFAULT 'coriot',
  -- La v1 no tiene padre; las demás versiones sí
  CHECK ((version = 1) = (documento_padre_id IS NULL))
);
-- Una sola versión vigente por familia de documento
CREATE UNIQUE INDEX IF NOT EXISTS documentos_una_vigente
  ON documentos ((COALESCE(documento_padre_id, id))) WHERE vigente;

-- Ingestas: cada procesamiento de un documento
CREATE TABLE IF NOT EXISTS ingestas (
  id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  documento_id      bigint NOT NULL REFERENCES documentos (id) ON DELETE CASCADE,
  inicio            timestamptz NOT NULL DEFAULT now(),
  fin               timestamptz,
  estado            text NOT NULL DEFAULT 'en_curso' CHECK (estado IN ('en_curso', 'ok', 'error')),
  error             text,
  extractor         text,
  modelo_embedding  text,
  perfil            text NOT NULL,
  num_fragmentos    int CHECK (num_fragmentos >= 0),
  activa            boolean NOT NULL DEFAULT false,
  CHECK (fin IS NULL OR fin >= inicio),
  -- Permite la FK compuesta desde fragmentos
  UNIQUE (id, documento_id)
);
CREATE INDEX IF NOT EXISTS ingestas_documento_idx ON ingestas (documento_id);
-- Una sola ingesta activa por documento y perfil (evita fragmentos duplicados)
CREATE UNIQUE INDEX IF NOT EXISTS ingestas_una_activa
  ON ingestas (documento_id, perfil) WHERE activa;

-- Fragmentos: trozos de texto que se buscan y se citan
CREATE TABLE IF NOT EXISTS fragmentos (
  id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  documento_id    bigint NOT NULL REFERENCES documentos (id) ON DELETE CASCADE,
  ingesta_id      bigint NOT NULL,
  orden           int NOT NULL CHECK (orden >= 0),
  pagina_inicio   int CHECK (pagina_inicio > 0),
  pagina_fin      int CHECK (pagina_fin > 0),
  seccion         text,
  texto           text NOT NULL,
  num_tokens      int CHECK (num_tokens >= 0),
  texto_busqueda  tsvector GENERATED ALWAYS AS (to_tsvector('simple', texto)) STORED,
  UNIQUE (ingesta_id, orden),
  CHECK (pagina_inicio IS NULL OR pagina_fin IS NULL OR pagina_inicio <= pagina_fin),
  -- El fragmento pertenece al mismo documento que su ingesta
  FOREIGN KEY (ingesta_id, documento_id) REFERENCES ingestas (id, documento_id) ON DELETE CASCADE
);
-- ingesta_id ya queda indexado por UNIQUE (ingesta_id, orden)
CREATE INDEX IF NOT EXISTS fragmentos_documento_idx ON fragmentos (documento_id);
CREATE INDEX IF NOT EXISTS fragmentos_texto_busqueda_idx ON fragmentos USING gin (texto_busqueda);

-- Permisos de rag_app: leer y escribir datos, nada más
GRANT CONNECT ON DATABASE coriot_rag TO rag_app;
GRANT USAGE ON SCHEMA public TO rag_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON documentos, ingestas, fragmentos TO rag_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO rag_app;

COMMIT;
