\set ON_ERROR_STOP on
SELECT current_database() AS database_name \gset

BEGIN;
REVOKE CONNECT, TEMPORARY ON DATABASE :"database_name" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"database_name" TO medrag_reader;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO medrag_reader;
GRANT SELECT ON TABLE
    assertion_dates,
    assertions,
    concept_aliases,
    current_assertions,
    document_groups,
    group_links,
    readings,
    record_embeddings,
    source_corrections,
    source_pages,
    source_reviews
TO medrag_reader;
SELECT to_regclass('public.record_embedding_chunks') IS NOT NULL AS has_embedding_chunks \gset
\if :has_embedding_chunks
GRANT SELECT ON TABLE public.record_embedding_chunks TO medrag_reader;
\endif
COMMIT;
