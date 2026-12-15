CREATE TABLE collection_runs (
 id TEXT PRIMARY KEY, scope TEXT NOT NULL, state TEXT NOT NULL, revision INTEGER NOT NULL);
CREATE TABLE collection_steps (
 id TEXT PRIMARY KEY, run TEXT NOT NULL REFERENCES collection_runs(id),
 parent TEXT NOT NULL, endpoint TEXT NOT NULL, revision INTEGER NOT NULL, status TEXT NOT NULL);
CREATE TABLE collection_evidence (
 acquisition TEXT NOT NULL REFERENCES acquisitions(id) ON DELETE CASCADE,
 endpoint TEXT NOT NULL, revision INTEGER NOT NULL, run TEXT NOT NULL,
 period TEXT NOT NULL, category TEXT NOT NULL, document_type TEXT NOT NULL,
 PRIMARY KEY(acquisition,endpoint,revision,run));
CREATE INDEX evidence_entry ON collection_evidence(endpoint,period,category);
CREATE TABLE news_index (
 endpoint TEXT NOT NULL, item TEXT NOT NULL, metadata TEXT NOT NULL,
 first_seen TEXT NOT NULL, expires TEXT, PRIMARY KEY(endpoint,item));
CREATE INDEX news_item ON news_index(item);
CREATE TABLE collection_state (
 endpoint TEXT NOT NULL, scope TEXT NOT NULL, checked TEXT NOT NULL, progress TEXT NOT NULL,
 PRIMARY KEY(endpoint,scope));
PRAGMA user_version=2;
