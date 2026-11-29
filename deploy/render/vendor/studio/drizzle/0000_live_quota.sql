CREATE TABLE IF NOT EXISTS ppt_live_turns (
    grant_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    visitor_id TEXT NOT NULL,
    network_id TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('reserved','completed','failed')),
    result_cipher TEXT,
    failure_status INTEGER,
    PRIMARY KEY (grant_id, request_id)
);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS ppt_live_visitor ON ppt_live_turns (grant_id, visitor_id, created_at);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS ppt_live_network ON ppt_live_turns (grant_id, network_id);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS ppt_live_replay_expiry ON ppt_live_turns (created_at) WHERE result_cipher IS NOT NULL;
