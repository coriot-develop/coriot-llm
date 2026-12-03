-- 004: la raíz de una familia puede no ser la versión 1 (al borrar la v1 la siguiente pasa a raíz)
--      y nota opcional de cambios por versión
\set ON_ERROR_STOP on
BEGIN;
ALTER TABLE documentos DROP CONSTRAINT documentos_check;
ALTER TABLE documentos ADD CONSTRAINT documentos_familia_check
  CHECK (documento_padre_id IS NULL OR version > 1);
ALTER TABLE documentos ADD COLUMN nota_cambios text;
COMMIT;
