import array
import hashlib
import os
import sqlite3
from datetime import datetime, timezone

from lfx.custom.custom_component.component import Component
from lfx.io import BoolInput, HandleInput, IntInput, MessageTextInput, Output
from lfx.schema.data import Data


class VectorStoreSync(Component):
    display_name = "TTPL Vector Sync"
    description = (
        "Syncs documents into a local SQLite vector store: embeds only new or changed "
        "documents and deletes documents that no longer exist."
    )
    icon = "database"
    name = "TTPLVectorSync"

    inputs = [
        HandleInput(
            name="documents",
            display_name="Documents",
            input_types=["DataFrame", "Table"],
            info="Output of WordPress Fetcher (needs text, title, url, doc_id columns).",
        ),
        HandleInput(name="embedding", display_name="Embedding", input_types=["Embeddings"]),
        MessageTextInput(
            name="db_path",
            display_name="Database File",
            value="~/langflow/data/ttpl_vectors.sqlite",
            info="Where the vector store is saved. The Search component must point to the same file.",
        ),
        IntInput(name="chunk_size", display_name="Chunk Size (characters)", value=1000, advanced=True),
        IntInput(name="chunk_overlap", display_name="Chunk Overlap (characters)", value=150, advanced=True),
        MessageTextInput(
            name="document_prefix",
            display_name="Document Prefix",
            value="search_document: ",
            info="Task prefix added before embedding. nomic-embed-text expects 'search_document: '. "
            "Leave empty for other models.",
            advanced=True,
        ),
        BoolInput(
            name="allow_large_deletes",
            display_name="Allow Large Deletes",
            value=False,
            info="Safety switch. If off, a sync that would delete more than half of the stored "
            "documents is stopped (protects against a failed or partial fetch wiping the store).",
            advanced=True,
        ),
    ]

    outputs = [
        Output(display_name="Sync Report", name="report", method="sync"),
    ]

    # ---------- helpers ----------

    def _connect(self) -> sqlite3.Connection:
        path = os.path.expanduser(self.db_path.strip())
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        conn = sqlite3.connect(path)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                title TEXT,
                url TEXT,
                content_type TEXT,
                content_hash TEXT,
                modified_gmt TEXT,
                synced_at TEXT
            );
            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id TEXT PRIMARY KEY,
                doc_id TEXT REFERENCES documents(doc_id) ON DELETE CASCADE,
                chunk_index INTEGER,
                text TEXT,
                embedding BLOB
            );
            CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
            """
        )
        return conn

    def _chunk(self, text: str, header: str) -> list[str]:
        """Split text into ~chunk_size pieces on line boundaries; prefix each with the doc header."""
        size = max(200, int(self.chunk_size))
        overlap = max(0, min(int(self.chunk_overlap), size // 2))
        pieces = []
        for line in text.splitlines():
            line = line.strip()
            while len(line) > size:  # hard-split very long lines
                pieces.append(line[:size])
                line = line[size - overlap :]
            if line:
                pieces.append(line)

        chunks, current = [], ""
        for piece in pieces:
            if current and len(current) + 1 + len(piece) > size:
                chunks.append(current)
                tail = current[-overlap:] if overlap else ""
                if " " in tail:  # start the overlap at a word boundary
                    tail = tail.split(" ", 1)[1]
                current = (tail + "\n" + piece).strip() if tail else piece
            else:
                current = f"{current}\n{piece}" if current else piece
        if current:
            chunks.append(current)
        return [f"{header}\n\n{c}" for c in chunks] or [header]

    @staticmethod
    def _to_blob(vector) -> bytes:
        return array.array("f", [float(x) for x in vector]).tobytes()

    def _model_name(self) -> str:
        return str(getattr(self.embedding, "model", None) or type(self.embedding).__name__)

    # ---------- main ----------

    def sync(self) -> Data:
        df = self.documents
        records = df.to_dict("records") if hasattr(df, "to_dict") else list(df or [])
        incoming = {}
        for row in records:
            doc_id = str(row.get("doc_id") or "").strip()
            text = str(row.get("text") or "").strip()
            if doc_id and text:
                incoming[doc_id] = row
        if not incoming:
            msg = "No documents received. Check that the WordPress Fetcher ran successfully."
            raise ValueError(msg)

        conn = self._connect()
        try:
            model = self._model_name()
            prefix = self.document_prefix or ""
            stored_model = conn.execute("SELECT value FROM meta WHERE key='embedding_model'").fetchone()
            stored_prefix = conn.execute("SELECT value FROM meta WHERE key='document_prefix'").fetchone()
            settings_changed = bool(
                (stored_model and stored_model[0] != model) or (stored_prefix and stored_prefix[0] != prefix)
            )
            if settings_changed:
                self.log(f"Embedding model/prefix changed (was {stored_model}, now {model}); re-embedding everything.")
                conn.execute("DELETE FROM documents")

            existing = dict(conn.execute("SELECT doc_id, content_hash FROM documents").fetchall())

            to_delete = [d for d in existing if d not in incoming]
            if existing and len(to_delete) > len(existing) / 2 and not self.allow_large_deletes:
                msg = (
                    f"Stopped: this sync would delete {len(to_delete)} of {len(existing)} stored documents. "
                    "That usually means the fetch failed or was partial. If the deletions are intended, "
                    "turn on 'Allow Large Deletes' and run again."
                )
                raise ValueError(msg)

            new_ids, changed_ids, unchanged = [], [], 0
            for doc_id, row in incoming.items():
                content_hash = hashlib.sha256(str(row["text"]).encode("utf-8")).hexdigest()
                row["_hash"] = content_hash
                if doc_id not in existing:
                    new_ids.append(doc_id)
                elif existing[doc_id] != content_hash:
                    changed_ids.append(doc_id)
                else:
                    unchanged += 1

            # Deletions (chunks go with them via ON DELETE CASCADE)
            for doc_id in to_delete:
                conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))

            # Embed and upsert new/changed documents
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            embedded_chunks = 0
            for doc_id in new_ids + changed_ids:
                row = incoming[doc_id]
                title = str(row.get("title") or "")
                url = str(row.get("url") or "")
                body = str(row["text"])
                # Every chunk repeats the document header so it stays self-describing.
                header = f"Title: {title}\nURL: {url}"
                if body.startswith("Title:") and "\n\n" in body:
                    # Use the fetcher's own header block (Title, URL, Published, Last updated)
                    header, body = body.split("\n\n", 1)
                chunks = self._chunk(body, header)
                vectors = self.embedding.embed_documents([prefix + c for c in chunks])
                if len(vectors) != len(chunks):
                    msg = f"Embedding model returned {len(vectors)} vectors for {len(chunks)} chunks ({doc_id})."
                    raise ValueError(msg)

                conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
                conn.execute(
                    "INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        doc_id,
                        title,
                        url,
                        str(row.get("content_type") or ""),
                        row["_hash"],
                        str(row.get("modified_gmt") or ""),
                        now,
                    ),
                )
                conn.executemany(
                    "INSERT INTO chunks VALUES (?, ?, ?, ?, ?)",
                    [
                        (f"{doc_id}#{i}", doc_id, i, chunk, self._to_blob(vec))
                        for i, (chunk, vec) in enumerate(zip(chunks, vectors))
                    ],
                )
                embedded_chunks += len(chunks)

            dim = None
            first = conn.execute("SELECT embedding FROM chunks LIMIT 1").fetchone()
            if first:
                dim = len(first[0]) // 4
            for key, value in (
                ("embedding_model", model),
                ("document_prefix", prefix),
                ("dimension", str(dim)),
                ("last_sync", now),
            ):
                conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))
            conn.commit()

            total_docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            total_chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

        report = {
            "new": len(new_ids),
            "updated": len(changed_ids),
            "deleted": len(to_delete),
            "unchanged": unchanged,
            "chunks_embedded_this_run": embedded_chunks,
            "total_documents": total_docs,
            "total_chunks": total_chunks,
            "embedding_model": model,
            "dimension": dim,
            "db_file": os.path.expanduser(self.db_path.strip()),
            "last_sync": now,
        }
        summary = (
            f"new {report['new']} | updated {report['updated']} | deleted {report['deleted']} | "
            f"unchanged {report['unchanged']} | {embedded_chunks} chunks embedded | "
            f"store: {total_docs} docs / {total_chunks} chunks"
        )
        details = "\n".join(
            [summary, ""]
            + [f"+ new: {d}" for d in new_ids]
            + [f"~ updated: {d}" for d in changed_ids]
            + [f"- deleted: {d}" for d in to_delete]
        )
        self.log(details)
        self.status = summary
        return Data(data=report)
