-- Run once as the owner of a NEW sakhi_synthetic_demo database, through psql.
-- Stop on any error. These fixed roles must not already exist in the cluster.
\set ON_ERROR_STOP on
CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE ROLE sakhi_demo_migrate NOLOGIN;
CREATE ROLE sakhi_demo_runtime NOLOGIN;
\password sakhi_demo_migrate
\password sakhi_demo_runtime
GRANT CONNECT ON DATABASE sakhi_synthetic_demo TO sakhi_demo_migrate, sakhi_demo_runtime;
GRANT CREATE ON DATABASE sakhi_synthetic_demo TO sakhi_demo_migrate;
ALTER SCHEMA public OWNER TO sakhi_demo_migrate;
GRANT USAGE ON SCHEMA public TO sakhi_demo_runtime;
ALTER ROLE sakhi_demo_migrate LOGIN;
ALTER ROLE sakhi_demo_runtime LOGIN;
