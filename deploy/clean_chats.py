"""Delete chats that have had no new message for KEEP_DAYS days. Run daily by chatbot-cleanup.timer."""

import sqlite3
from pathlib import Path

KEEP_DAYS = 30
DB = Path.home() / "langflow/data/langflow.db"

db = sqlite3.connect(f"file:{DB}?mode=rw", uri=True, timeout=30)
with db:
    deleted = db.execute(
        "DELETE FROM message WHERE session_id IN ("
        " SELECT session_id FROM message GROUP BY session_id"
        " HAVING MAX(timestamp) < datetime('now', ?))",
        (f"-{KEEP_DAYS} days",),
    ).rowcount
kept = db.execute("SELECT COUNT(*) FROM message").fetchone()[0]
db.close()
print(f"Deleted {deleted} messages older than {KEEP_DAYS} days, kept {kept}.")