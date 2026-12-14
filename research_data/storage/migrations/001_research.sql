BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS state (singleton INTEGER PRIMARY KEY CHECK(singleton=1), rev INTEGER NOT NULL, generation TEXT NOT NULL, enabled INTEGER NOT NULL);
INSERT OR IGNORE INTO state VALUES (1,0,lower(hex(randomblob(16))),1);
CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS objects (
 kind TEXT NOT NULL, id TEXT NOT NULL, revision INTEGER NOT NULL, hidden INTEGER DEFAULT 0,
 conflict INTEGER DEFAULT 0, restricted INTEGER DEFAULT 0, PRIMARY KEY(kind,id));
CREATE TABLE IF NOT EXISTS versions (
 kind TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL, since INTEGER NOT NULL, until INTEGER,
 effective TEXT NOT NULL, published TEXT, source TEXT, platform TEXT, body TEXT, body_hash TEXT,
 payload TEXT NOT NULL, PRIMARY KEY(kind,id,version), FOREIGN KEY(kind,id) REFERENCES objects ON DELETE CASCADE);
CREATE UNIQUE INDEX IF NOT EXISTS current_version ON versions(kind,id) WHERE until IS NULL;
CREATE INDEX IF NOT EXISTS version_lookup ON versions(kind,id,since);
CREATE INDEX IF NOT EXISTS author_time ON versions(kind,source,published DESC,id DESC);
CREATE INDEX IF NOT EXISTS global_time ON versions(kind,published DESC,id DESC);
CREATE TABLE IF NOT EXISTS acquisitions (
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, item TEXT NOT NULL, version INTEGER NOT NULL,
 channel TEXT NOT NULL, locator TEXT NOT NULL, acquired TEXT NOT NULL, rev INTEGER NOT NULL,
 batch TEXT, rule TEXT NOT NULL, format TEXT NOT NULL, raw BLOB NOT NULL, digest TEXT NOT NULL,
 FOREIGN KEY(kind,item,version) REFERENCES versions ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS acquisition_details (
 id TEXT PRIMARY KEY REFERENCES acquisitions(id) ON DELETE CASCADE,
 origin TEXT NOT NULL, attachments TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS by_version ON acquisitions(kind,item,version,acquired);
CREATE INDEX IF NOT EXISTS channel_time ON acquisitions(channel,acquired);
CREATE TABLE IF NOT EXISTS links (
 kind TEXT NOT NULL, owner TEXT NOT NULL, version INTEGER NOT NULL, target TEXT NOT NULL,
 relation TEXT NOT NULL, PRIMARY KEY(kind,owner,version,target,relation),
 FOREIGN KEY(kind,owner,version) REFERENCES versions ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS target_links ON links(target,relation,kind,owner);
CREATE INDEX IF NOT EXISTS pending_refs ON links(relation,target,owner);
CREATE TABLE IF NOT EXISTS bindings (platform TEXT,external TEXT,source TEXT UNIQUE,directory TEXT UNIQUE COLLATE NOCASE, PRIMARY KEY(platform,external));
CREATE TABLE IF NOT EXISTS aliases (alias TEXT COLLATE NOCASE,platform TEXT,source TEXT NOT NULL, PRIMARY KEY(platform,alias));
CREATE TABLE IF NOT EXISTS history (rev INTEGER,kind TEXT,id TEXT,action TEXT,at TEXT, PRIMARY KEY(rev,kind,id,action));
CREATE TABLE IF NOT EXISTS purge_state (singleton INTEGER PRIMARY KEY CHECK(singleton=1), total INTEGER NOT NULL);
INSERT OR IGNORE INTO purge_state VALUES (1,0);
CREATE TABLE IF NOT EXISTS tombstones (kind TEXT,id TEXT, rev INTEGER, PRIMARY KEY(kind,id));
CREATE TABLE IF NOT EXISTS files (digest TEXT PRIMARY KEY,mime TEXT, path TEXT, pending INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS jobs (job TEXT PRIMARY KEY, usd TEXT NOT NULL, posts INTEGER NOT NULL, rev INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS attempts (id TEXT PRIMARY KEY,job TEXT REFERENCES jobs,scope TEXT,cost TEXT,posts INTEGER,status TEXT);
CREATE TABLE IF NOT EXISTS windows (scope TEXT PRIMARY KEY,author TEXT,mode TEXT,start TEXT,stop TEXT,cursor TEXT,history TEXT);
CREATE TABLE IF NOT EXISTS members (scope TEXT REFERENCES windows, id TEXT, PRIMARY KEY(scope,id));
CREATE TABLE IF NOT EXISTS gaps (scope TEXT,id TEXT,reason TEXT,amount INTEGER);
CREATE INDEX IF NOT EXISTS gap_item ON gaps(id,scope);
CREATE TABLE IF NOT EXISTS batches (id TEXT PRIMARY KEY, fingerprint TEXT, lastRev INTEGER, progress INTEGER, result TEXT);
CREATE TABLE IF NOT EXISTS legacy (name TEXT, rowdata TEXT);
PRAGMA user_version=1;
COMMIT;
