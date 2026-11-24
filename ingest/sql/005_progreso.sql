-- 005: progreso del procesamiento de cada subida (lo escribe el servicio de ingesta, lo lee la página)
\set ON_ERROR_STOP on
BEGIN;
ALTER TABLE subidas ADD COLUMN progreso jsonb;
COMMIT;
