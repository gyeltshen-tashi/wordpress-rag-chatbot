import math
import os
import re
import sqlite3
from collections import Counter
from datetime import date

import numpy as np

from lfx.custom.custom_component.component import Component
from lfx.io import HandleInput, IntInput, MessageTextInput, Output, StrInput
from lfx.schema.message import Message


DEFAULT_DB_PATH = "~/langflow/data/ttpl_vectors.sqlite"
SHORT_PAGE = 2200  # characters; longer pages are still sent as pieces

class VectorStoreSearch(Component):
    display_name = "TTPL Website Search"
    description = (
        "Search the Thimphu TechPark Limited (TTPL) website knowledge base: products (ePIS, TheGateway, "
        "Tender.bt, ERP/SAP, AI CustCare), services, projects, vacancies, tenders, announcements, "
        "management and contact details. Returns relevant passages with the page URL to cite."
    )
    icon = "search"
    name = "TTPLVectorSearch"

    inputs = [
        MessageTextInput(
            name="search_query",
            display_name="Search Query",
            info="What to look up, e.g. 'What is ePIS?' or 'current vacancies'.",
            tool_mode=True,
        ),
        HandleInput(name="embedding", display_name="Embedding", input_types=["Embeddings"]),
        StrInput(
            name="db_path",
            display_name="Database File",
            value=DEFAULT_DB_PATH,
            info="Must be the same file the TTPL Vector Sync component writes to.",
        ),
        IntInput(name="top_k", display_name="Number of Results", value=5),
        IntInput(
            name="max_per_page",
            display_name="Max Chunks per Page",
            value=2,
            info="Stops one long page from filling all the result slots.",
            advanced=True,
        ),
        StrInput(
            name="query_prefix",
            display_name="Query Prefix",
            value="search_query: ",
            info="Task prefix for the query. nomic-embed-text expects 'search_query: '. Leave empty for other models.",
            advanced=True,
        ),
    ]

    outputs = [
        Output(display_name="Results", name="results", method="search"),
    ]

    MONTHS = {
        m: i
        for i, m in enumerate(
            ["january", "february", "march", "april", "may", "june", "july",
             "august", "september", "october", "november", "december"],
            start=1,
        )
    }
    MONTH_RE = "(january|february|march|april|may|june|july|august|september|october|november|december)"
    DAY_FIRST = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+" + MONTH_RE + r",?\s+(\d{4})", re.IGNORECASE)
    MONTH_FIRST = re.compile(
        r"\b" + MONTH_RE + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s*[-\u2013]\s*(\d{1,2}))?,?\s+(\d{4})",
        re.IGNORECASE,
    )
    POST_URL = re.compile(r"/(\d{4})/(\d{2})/(\d{2})/")

    # Which kind of notice a question asks about (first pattern) and which posts belong to it (second).
    NOTICE_KINDS = {
        "vacancy": (
            re.compile(r"\b(vacanc\w*|jobs?|hiring|recruit\w*|positions?|careers?|openings?|employment)\b", re.I),
            re.compile(r"vacanc|hiring|recruit|apply today|employment", re.I),
        ),
        "tender": (
            re.compile(r"\b(tenders?|bids?|bidding|quotations?|auctions?|procurement|nit|niq)\b", re.I),
            re.compile(r"tender|quotation|auction|\bnit\b|\bniq\b|bidding", re.I),
        ),
        "event": (
            re.compile(r"\b(events?|registrations?|forums?|workshops?|competitions?|hackathons?|startups?)\b", re.I),
            None,  # any dated post that is not a vacancy or a tender
        ),
    }

    @classmethod
    def notice_kind(cls, title: str, url: str) -> str:
        for kind, (_, post_pattern) in cls.NOTICE_KINDS.items():
            if post_pattern is not None and post_pattern.search(f"{title} {url}"):
                return kind
        return "event"

    TABLE_HEADERS = {"position", "position title", "sn", "position applied", "category", "name", "function"}

    @classmethod
    def subject(cls, text: str) -> str:
        """Pull out what a notice is about, so the LLM can copy it instead of the generic title."""
        body = text.split("\n\n", 1)[1] if "\n\n" in text else text
        quoted = re.search(r"[\u201c\"]([^\u201d\"]{6,150})[\u201d\"]", body)
        if quoted:
            return quoted.group(1).strip()
        listed = re.search(r"following (?:tenders|Tenders)[^:]*:\s*\n((?:\s*(?:\d+\.|-)\s*.+\n?){1,6})", body)
        if listed:
            items = [re.sub(r"^\s*(?:\d+\.|-)\s*", "", line).strip() for line in listed.group(1).splitlines()]
            items = [i for i in items if i]
            if items:
                return "; ".join(items[:4])
        disposal = re.search(r"(disposal of [^.\n]{5,150})", body, re.IGNORECASE)
        if disposal:
            return disposal.group(1).strip().rstrip(",")
        positions = []
        for line in body.splitlines():
            if not line.startswith("|"):
                continue
            cells = [c.strip() for c in line.strip("|").split("|") if c.strip()]
            cells = [c for c in cells if not c.isdigit()]
            if cells and cells[0].lower() not in cls.TABLE_HEADERS and len(cells[0]) < 70 and not cells[0].startswith("XXX") and not cells[0].endswith("?"):
                positions.append(cells[0])
        if not positions:
            # Some tables come out with one cell per line and "|" lines in between.
            # The position name is the cell right before the "Slot" number (e.g. "Business Analyst" then "2").
            cells, current = [], []
            for line in body.splitlines():
                if line.strip() == "|":
                    cells.append(" ".join(current).strip())
                    current = []
                else:
                    current.append(line.strip())
            for cell, after in zip(cells, cells[1:]):
                if (after.isdigit() and cell and len(cell) < 70 and cell.lower() not in cls.TABLE_HEADERS
                        and cell[0] not in "\u00b7.-"):
                    positions.append(cell)
        if positions:
            return "positions: " + "; ".join(list(dict.fromkeys(positions))[:8])
        return ""

    @classmethod
    def date_check(cls, text: str, url: str, today: date) -> str:
        """Compare dates found in a dated post with today, so the LLM doesn't have to do date math."""
        if not cls.POST_URL.search(url or ""):
            return ""  # only news-style posts (tenders, vacancies, events) are time-sensitive
        found = {}
        for day, month, year in cls.DAY_FIRST.findall(text):
            parts = (int(year), cls.MONTHS[month.lower()], int(day))
            found[parts] = None
        for month, day, end_day, year in cls.MONTH_FIRST.findall(text):
            # for a range like "March 18-20, 2026" the last day is what matters
            parts = (int(year), cls.MONTHS[month.lower()], int(end_day or day))
            found[parts] = None
        dates = []
        for y, m, d in found:
            try:
                dates.append(date(y, m, d))
            except ValueError:
                continue
        pub = re.search(r"Published: (\d{4}-\d{2}-\d{2})", text)
        about = cls.subject(text)
        published = (f" | about: {about}" if about else "") + (f" | published {pub.group(1)}" if pub else "")
        if dates:
            future = [dt for dt in dates if dt >= today]
            if future:
                dt = min(future)
                days = (dt - today).days
                when = "today" if days == 0 else f"in {days} days"
                return f"STATUS: MAY BE OPEN | date {dt.strftime('%d %B %Y')} is {when}{published}"
            dt = max(dates)
            return (
                f"STATUS: CLOSED | last date mentioned {dt.strftime('%d %B %Y')} "
                f"(passed {(today - dt).days} days ago){published}"
            )
        if pub:
            age = (today - date(*map(int, pub.group(1).split("-")))).days
            if age > 45:
                return f"STATUS: PROBABLY CLOSED | no deadline stated{published} ({age} days ago)"
            return f"STATUS: RECENT | no deadline stated{published} ({age} days ago)"
        return ""

    @staticmethod
    def notice_entry(check: str, title: str, url: str) -> dict:
        """Turn a STATUS line into plain text a visitor can read, plus the group the notice belongs to."""
        status = re.search(r"STATUS: ([A-Z][A-Z ]*[A-Z])", check)
        label = status.group(1) if status else ""
        group = {"MAY BE OPEN": "open", "RECENT": "recent"}.get(label, "closed")
        about = re.search(r"about: ([^|]+)", check)
        what = about.group(1).strip() if about else title
        # several items are separated by "; ", because a job title can contain commas
        items = what.removeprefix("positions: ").split("; ")
        pub = re.search(r"published (\d{4}-\d{2}-\d{2})", check)
        published = date.fromisoformat(pub.group(1)).strftime("%d %B %Y").lstrip("0") if pub else ""

        if group == "closed":
            last = re.search(r"last date mentioned ([^(|]+?)\s*\(", check)
            state = f"closed, last date {last.group(1).lstrip('0')}" if last else f"probably closed, published {published}"
            text = f"- {'; '.join(items)} ({state}): {url}"
        else:
            upcoming = re.search(r"\| date (.+?) is (today|in \d+ days)", check)
            when = (
                f"Last date: {upcoming.group(1).lstrip('0')} ({upcoming.group(2)})"
                if upcoming
                else f"Published: {published} (no closing date given)"
            )
            text = "\n".join([f"- {item}" for item in items] + [when, f"Details: {url}"])
        return {
            "group": group,
            "published": pub.group(1) if pub else "",
            "text": text,
            "label": label,
            "subject": f"{title} {what}",
        }

    @staticmethod
    def notice_answer(entries: list, kinds: list) -> str:
        """Write the visitor-ready answer: what is open, what is recent, or that nothing is open."""
        name = " or ".join(kinds) + " notice" if kinds else "notice"

        def count(n: int, word: str) -> str:
            return f"{n} {word} {name}" + ("" if n == 1 else "s")

        groups = {g: [e["text"] for e in entries if e["group"] == g] for g in ("open", "recent", "closed")}
        parts = []
        if groups["open"]:
            n = len(groups["open"])
            parts.append(f"There {'is' if n == 1 else 'are'} {count(n, 'open')} right now.")
            parts += groups["open"]
        if groups["recent"]:
            n = len(groups["recent"])
            no_date = "it doesn't give a closing date" if n == 1 else "they don't give a closing date"
            parts.append(
                f"{'I also found' if groups['open'] else 'I found'} {count(n, 'recent')}, but {no_date}, "
                f"so please check whether {'it is' if n == 1 else 'they are'} still open."
            )
            parts += groups["recent"]
        if not parts:
            text = f"There are no open {name}s right now."
            if groups["closed"]:
                text += " The latest ones, now closed, were:\n" + "\n".join(groups["closed"])
            parts.append(text)
        return "\n\n".join(parts)

    # "Where do I submit a bid?" and "Who holds the position of ...?" are not about which notices are open.
    NOT_ABOUT_NOTICES = re.compile(
        r"\b(how|where)\b.*\b(apply|submit|send|register|participate)\b|^\s*who\b", re.I
    )
    # "What jobs were advertised recently?" also wants the closed notices.
    HISTORY = re.compile(r"\b(recent|recently|past|previous|previously|earlier|closed|history|advertised|latest)\b", re.I)
    # Words that say nothing about WHICH notice is meant.
    GENERIC_WORDS = set(
        "open opened opening openings close closed still now right current currently available active new latest "
        "recent recently past previous previously earlier history advertised advertise published list show give all "
        "upcoming notice notices tender tenders auction auctions bid bids bidding quotation quotations procurement "
        "nit niq job jobs vacancy vacancies vacant position positions post posts role roles career careers hiring "
        "hire recruit recruiting recruitment employment event events registration date deadline last apply today "
        "moment inviting announcement announced company and there been being "
        "january february march april may june july august september october november december".split()
    )

    @classmethod
    def asked_about(cls, query: str, entries: list) -> list:
        """Find the notice(s) the visitor means, e.g. "HVAC" in "Is the auction for the HVAC system still open?"."""
        words = {w for w in cls.tokens(query) if w not in cls.GENERIC_WORDS and len(w) > 2 and not w.isdigit()}
        if not words:
            return []

        def hits(entry: dict) -> int:
            subject = set(cls.tokens(entry["subject"]))
            return sum(any(w == t or (len(w) > 4 and len(t) > 4 and (w.startswith(t) or t.startswith(w)))
                           for t in subject) for w in words)

        scored = [(hits(e), e) for e in entries]
        best = max((n for n, _ in scored), default=0)
        if best == 0:
            return []
        found = [e for n, e in scored if n == best]
        # If one of them is still open, the older closed ones don't matter.
        return [e for e in found if e["group"] != "closed"] or found[:1]

    @staticmethod
    def one_notice_answer(entry: dict) -> str:
        intro = {
            "MAY BE OPEN": "This notice is open right now:",
            "RECENT": "This notice doesn't give a closing date, so please check whether it is still open:",
            "PROBABLY CLOSED": "This notice is probably closed:",
        }.get(entry["label"], "This notice is closed:")
        return f"{intro}\n{entry['text']}"

    STOPWORDS = set(
        "a an and are as at be by can do does for from has have how i in is it its me my of on or the "
        "to was what when where which who whom why will with you your ttpl thimphu techpark limited "
        "please tell about there any".split()
    )

    @classmethod
    def tokens(cls, text: str) -> list:
        return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in cls.STOPWORDS and len(t) > 1]

    @classmethod
    def people_matches(cls, query: str, full_text: dict, limit: int = 10) -> list:
        """Exact lines from the people directories that best match the question's words
        (e.g. "ceo" -> the CEO's lines). A line must contain every word of the question, or all but
        one when at least two words match (so "What position does Jane Doe hold?" still finds
        Jane Doe). Returns [] when nothing matches or too many lines match."""
        same = {"lead": "head", "leader": "head", "chairperson": "chairman"}
        # Words that describe the question, not the person ("what is X's role on the board?").
        ignore = {"role", "position", "title", "designation", "job", "work", "working", "member", "part"}

        def words(text):
            # "heads" ~ "head", "analysts" ~ "analyst", "lead" ~ "head"
            out = set()
            for t in cls.tokens(text):
                t = t[:-1] if t.endswith("s") and len(t) > 3 else t
                if t not in ignore:
                    out.add(same.get(t, t))
            return out

        wanted = words(query)
        if not wanted:
            return []
        scored = []
        for url, text in full_text.items():
            in_list = False
            for line in text.splitlines():
                if line.startswith("One line per person"):
                    in_list = True
                    continue
                person_row = in_list and line.startswith("- ") and " | " in line
                key_role = line.startswith("- ") and " is the " in line and ". Listed on the " in line
                no_name = line.startswith(("Positions listed on this page without", "Roles shown on the website without"))
                if not (person_row or key_role or no_name):
                    continue
                hits = len(wanted & words(line))
                if hits:
                    needs_link = person_row or (no_name and "page:" not in line)
                    scored.append((hits, line + (f" (page: {url})" if needs_link else "")))
        best = max((hits for hits, _ in scored), default=0)
        if not (best == len(wanted) or (best >= 2 and best == len(wanted) - 1)):
            return []
        found = list(dict.fromkeys(line for hits, line in scored if hits == best))
        return found if len(found) <= limit else []

    @classmethod
    def bm25_scores(cls, query: str, docs: list, k1: float = 1.5, b: float = 0.75):
        """Classic keyword ranking: rewards chunks containing the query's rare words."""
        q_terms = set(cls.tokens(query))
        if not q_terms:
            return [0.0] * len(docs)
        doc_tokens = [cls.tokens(d) for d in docs]
        avg_len = sum(len(t) for t in doc_tokens) / max(1, len(doc_tokens))
        df = Counter(term for toks in doc_tokens for term in set(toks) if term in q_terms)
        n = len(docs)
        scores = []
        for toks in doc_tokens:
            tf = Counter(t for t in toks if t in q_terms)
            score = 0.0
            for term, freq in tf.items():
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * freq * (k1 + 1) / (freq + k1 * (1 - b + b * len(toks) / max(1.0, avg_len)))
            scores.append(score)
        return scores

    def search(self) -> Message:
        query = (self.search_query or "").strip()
        if not query:
            return Message(text="No search query was given.")

        path = os.path.expanduser((self.db_path or "").strip() or DEFAULT_DB_PATH)
        if not os.path.exists(path):
            msg = f"Vector store not found at {path}. Run the TTPL Sync flow first."
            raise ValueError(msg)

        conn = sqlite3.connect(path)
        try:
            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            rows = conn.execute(
                "SELECT c.text, c.embedding, d.title, d.url FROM chunks c "
                "JOIN documents d ON c.doc_id = d.doc_id ORDER BY c.doc_id, c.chunk_index"
            ).fetchall()
        finally:
            conn.close()
        if not rows:
            return Message(text="The knowledge base is empty. Run the TTPL Sync flow first.")

        model = str(getattr(self.embedding, "model", None) or type(self.embedding).__name__)
        if meta.get("embedding_model") and meta["embedding_model"] != model:
            msg = (
                f"Embedding model mismatch: the store was built with '{meta['embedding_model']}' "
                f"but this search uses '{model}'. Use the same model in both flows."
            )
            raise ValueError(msg)

        query_vec = np.asarray(self.embedding.embed_query((self.query_prefix or "") + query), dtype=np.float32)
        matrix = np.stack([np.frombuffer(r[1], dtype=np.float32) for r in rows])
        if matrix.shape[1] != query_vec.shape[0]:
            msg = f"Vector size mismatch (store {matrix.shape[1]}, query {query_vec.shape[0]})."
            raise ValueError(msg)

        norms = np.linalg.norm(matrix, axis=1) * (np.linalg.norm(query_vec) or 1.0)
        scores = matrix @ query_vec / np.where(norms == 0, 1.0, norms)
        # Hybrid search: take turns picking from the meaning-based list and the keyword list (round-robin),
        # so an exact keyword match (names, codes, acronyms) always makes it into the top results.
        keyword = self.bm25_scores(query, [r[0] for r in rows])
        vector_order = [int(i) for i in np.argsort(-scores)]
        keyword_order = [int(i) for i in np.argsort(-np.asarray(keyword)) if keyword[i] > 0]
        merged, seen_idx = [], set()
        for pair in zip(vector_order, keyword_order + [None] * (len(vector_order) - len(keyword_order))):
            for i in pair:
                if i is not None and i not in seen_idx:
                    seen_idx.add(i)
                    merged.append(i)

        limit = max(1, int(self.top_k))
        per_page = max(1, int(getattr(self, "max_per_page", 2) or 2))
        order, used = [], {}
        for idx in merged:
            url = rows[idx][3]
            cap = 1 if self.POST_URL.search(url or "") else per_page
            if used.get(url, 0) >= cap:
                continue
            used[url] = used.get(url, 0) + 1
            order.append(idx)
            if len(order) == limit:
                break

        # Rebuild each post's full text (header once + every chunk body) for the STATUS line.
        full_text = {}
        for text, _, _, url in rows:
            header, _, body = text.partition("\n\n")
            if url not in full_text:
                full_text[url] = [header, body]
            else:
                full_text[url].append(body)
        full_text = {u: "\n\n".join([parts[0], "\n".join(parts[1:])]) for u, parts in full_text.items()}

        today = date.today()
        blocks, summaries = [], []
        whole_pages = set()
        for rank, idx in enumerate(order, start=1):
            text, _, title, url = rows[idx]
            # Short page: give the model the whole page, so a list that was cut between two pieces is complete.
            if url in whole_pages:
                continue
            if len(full_text[url]) <= SHORT_PAGE:
                text = full_text[url]
                whole_pages.add(url) 
            check = self.date_check(full_text.get(url, text), url, today)
            if check:
                summaries.append(self.notice_entry(check, title, url))
            check_line = f"{check}\n" if check else ""
            blocks.append(f"[{rank}] {title} ({url}) | relevance {scores[idx]:.2f}\n{check_line}{text}")
        # Questions about vacancies, tenders or events: check EVERY dated post of that kind, not just the
        # search hits. Notices are titled loosely ("We Are Hiring", "Auction Notice"), so similarity search
        # alone can miss the one notice that is open today.
        wanted = [kind for kind, (question_pattern, _) in self.NOTICE_KINDS.items() if question_pattern.search(query)]
        scope = ""
        if wanted:
            titles = {r[3]: r[2] for r in rows}
            summaries = []
            for url, text in full_text.items():
                if self.POST_URL.search(url) and self.notice_kind(titles.get(url, ""), url) in wanted:
                    check = self.date_check(text, url, today)
                    if check:
                        summaries.append(self.notice_entry(check, titles.get(url, ""), url))
            scope = f"checked all {len(summaries)} {' and '.join(wanted)} notices on the website"

        # Count and group the notices in code, so the model never has to work out "is anything open?" itself.
        # A notice without a closing date is reported as "recent", never as open.
        summaries.sort(key=lambda entry: entry["published"], reverse=True)
        current = [e for e in summaries if e["group"] != "closed"]
        closed = [e for e in summaries if e["group"] == "closed"]
        every_closed = closed
        if wanted:
            closed = closed[:3]  # the full history isn't useful; show the most recent closed ones
        scope = scope or f"out of the {len(summaries)} notices found by this search"
        summary_block = ""
        if summaries and not self.NOT_ABOUT_NOTICES.search(query):
            asked = self.asked_about(query, current + every_closed) if wanted else []
            if asked:
                answer = "\n\n".join(self.one_notice_answer(e) for e in asked)
            else:
                answer = self.notice_answer(current + closed, wanted)
                if current and closed and self.HISTORY.search(query):
                    answer += "\n\nEarlier notices:\n" + "\n".join(e["text"] for e in closed)
            summary_block = (
                f"NOTICE SUMMARY (written by code, {scope}; for questions about tenders, auctions, vacancies "
                f"or events, copy this text exactly as it is):\n{answer}\nEND OF NOTICE SUMMARY\n\n"
            )
        # Who-is questions: look the person or role up directly in the directories (deterministic),
        # instead of hoping the right chunk wins the similarity ranking.
        matches = self.people_matches(query, full_text)
        people_block = (
            "PEOPLE MATCHES (exact lines from the people directories that match the question; "
            "for questions about who someone is or who holds a role, answer from these lines):\n"
            + "\n".join(matches) + "\n\n"
            if matches
            else ""
        )
        result = (
            f"Today's date: {today.isoformat()} ({today.strftime('%A, %d %B %Y')})\n"
            "Dated posts have a STATUS line computed by code. Rely on it, but do not show its labels; "
            "do not change or guess dates.\n\n"
            + people_block
            + summary_block
            + "DETAILED RESULTS:\n\n"
            + "\n\n---\n\n".join(blocks)
        )

        self.status = f"{len(order)} results for: {query}"
        return Message(text=result)
