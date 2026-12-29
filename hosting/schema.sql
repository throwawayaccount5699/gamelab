-- The D1 database of the hosted copy's gate (WEB-15). Times are whole seconds since 1970 (UTC); hashes are lower-case hex.
-- The Worker (hosting/worker/src/gate.mjs) reads and writes it; `tools.web gate` writes invites and removes rows.
-- No secret is stored: a passkey row holds a public key, invites and sessions hold the SHA-256 of what the holder has.

-- At most one open registration code. A new one replaces it (INSERT OR REPLACE with id 1 and tries 0), which also ends every
-- registration begun with the old one. hash: SHA-256 of the code in capitals without spaces and hyphens. Dead at 100 wrong tries.
CREATE TABLE IF NOT EXISTS invites (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  hash TEXT NOT NULL,
  expires INTEGER NOT NULL,
  tries INTEGER NOT NULL
);

-- id: SHA-256 of the credential id's bytes, so a command can name a passkey with hex alone. Deleting the row ends its sessions.
CREATE TABLE IF NOT EXISTS passkeys (
  id TEXT PRIMARY KEY,
  credential TEXT NOT NULL,  -- the credential id, base64url
  public_key TEXT NOT NULL,  -- COSE, base64url
  count INTEGER NOT NULL,    -- the authenticator's sign count
  created INTEGER NOT NULL,
  used INTEGER
);

-- hash: SHA-256 of the cookie's text.
CREATE TABLE IF NOT EXISTS sessions (
  hash TEXT PRIMARY KEY,
  passkey TEXT NOT NULL REFERENCES passkeys (id) ON DELETE CASCADE,
  expires INTEGER NOT NULL
);

-- Open challenges, each spent by the first reply that names it. invite: the hash of the code a registration began with.
CREATE TABLE IF NOT EXISTS challenges (
  challenge TEXT PRIMARY KEY,
  kind TEXT NOT NULL,        -- 'register' or 'login'
  invite TEXT,
  expires INTEGER NOT NULL
);

-- Sign-in requests of one address (its SHA-256) since `start`.
CREATE TABLE IF NOT EXISTS limits (
  who TEXT PRIMARY KEY,
  start INTEGER NOT NULL,
  n INTEGER NOT NULL
);
