-- 003: tabla proyectos (documentos.proyecto -> proyecto_id) y tabla subidas (cola de la página de subida)
\set ON_ERROR_STOP on
BEGIN;

CREATE TABLE proyectos (
  id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  nombre    text NOT NULL UNIQUE CHECK (btrim(nombre) <> ''),
  creado_en timestamptz NOT NULL DEFAULT now()
);

INSERT INTO proyectos (nombre)
SELECT DISTINCT btrim(proyecto) FROM documentos
WHERE proyecto IS NOT NULL AND btrim(proyecto) <> '';

ALTER TABLE documentos ADD COLUMN proyecto_id bigint REFERENCES proyectos(id);

UPDATE documentos d SET proyecto_id = p.id
FROM proyectos p WHERE p.nombre = btrim(d.proyecto);

DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM documentos
             WHERE proyecto IS NOT NULL AND btrim(proyecto) <> '' AND proyecto_id IS NULL) THEN
    RAISE EXCEPTION 'Hay documentos con proyecto que no pasaron a proyecto_id';
  END IF;
END $$;

ALTER TABLE documentos DROP COLUMN proyecto;
CREATE INDEX documentos_proyecto_idx ON documentos (proyecto_id);

CREATE TABLE subidas (
  id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  archivo_original     text NOT NULL,
  ruta_temporal        text NOT NULL,
  hash_sha256          text NOT NULL CHECK (hash_sha256 ~ '^[0-9a-f]{64}$'),
  subido_por           text NOT NULL,
  fecha_subida         timestamptz NOT NULL DEFAULT now(),
  estado               text NOT NULL DEFAULT 'revision'
                       CHECK (estado IN ('revision','en_cola','procesando','listo','repetido','error')),
  metadatos_propuestos jsonb,
  metadatos            jsonb,
  confirmado_en        timestamptz,
  actualizado          timestamptz NOT NULL DEFAULT now(),
  documento_id         bigint REFERENCES documentos(id) ON DELETE SET NULL,
  error                text,
  CHECK ((metadatos IS NULL) = (confirmado_en IS NULL)),
  CHECK (estado NOT IN ('en_cola','procesando','listo') OR confirmado_en IS NOT NULL)
);
CREATE INDEX subidas_en_cola_idx ON subidas (confirmado_en) WHERE estado = 'en_cola';

GRANT SELECT, INSERT, UPDATE, DELETE ON proyectos, subidas TO rag_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO rag_app;

COMMIT;
