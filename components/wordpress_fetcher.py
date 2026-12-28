import html
import json
import re
import urllib.error
import urllib.request
from html.parser import HTMLParser

from lfx.custom.custom_component.component import Component
from lfx.io import IntInput, MessageTextInput, MultilineInput, Output
from lfx.schema.dataframe import DataFrame


class WordPressFetcher(Component):
    display_name = "WordPress Fetcher"
    description = "Fetches published posts and pages from a WordPress site as clean text with metadata."
    icon = "globe"
    name = "WordPressFetcher"

    inputs = [
        MessageTextInput(
            name="site_url",
            display_name="Site URL",
            value="https://thimphutechpark.bt",
        ),
        MessageTextInput(
            name="content_types",
            display_name="Content Types",
            value="posts,pages",
            info="Comma-separated REST bases to fetch, e.g. posts,pages",
        ),
        MessageTextInput(
            name="exclude_patterns",
            display_name="Exclude Patterns",
            value="/sitemap/, /tender-2/, /career-2/, /general/, /press-release/, /sap-implemenation/, shortlisted, selected candidates, /employee-form/, /erecruitment/",
            info="Comma-separated text; items whose title or URL contains any of these (case-insensitive) are skipped.",
        ),
        MultilineInput(
            name="supplement",
            display_name="Supplement Documents",
            value="",
            info=(
                "Hand-written documents for content the API can't read (e.g. image-only pages). "
                "Separate documents with a line containing only ---. Each starts with "
                "'Title: ...' and 'URL: ...' lines."
            ),
        ),
        IntInput(
            name="min_chars",
            display_name="Minimum Text Length",
            value=80,
            info="Items whose cleaned text is shorter than this are skipped (e.g. empty pages).",
            advanced=True,
        ),
        IntInput(name="timeout", display_name="Timeout (seconds)", value=30, advanced=True),
    ]

    outputs = [
        Output(display_name="Documents", name="documents", method="build_documents"),
    ]

    class _TextExtractor(HTMLParser):
        """Turns WordPress/Elementor HTML into readable text, keeping link URLs."""

        SKIP = {"script", "style", "noscript", "svg", "iframe", "image_lists", "sr7-module"}
        BLOCK = {
            "p", "div", "br", "ul", "ol", "li", "table", "tr", "section", "article",
            "h1", "h2", "h3", "h4", "h5", "h6", "sr7-slide", "sr7-txt",
        }

        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.parts = []
            self.skip_depth = 0
            self.cell_depth = 0
            self.href_stack = []
            self.images = []

        def _block_break(self):
            # Inside a table cell, keep text on one line so each table row stays readable.
            self.parts.append(" " if self.cell_depth else "\n")

        def handle_starttag(self, tag, attrs):
            if tag in self.SKIP:
                self.skip_depth += 1
                return
            if self.skip_depth:
                return
            if tag in self.BLOCK:
                self._block_break()
            if tag == "li":
                self.parts.append("- ")
            elif tag in ("td", "th"):
                self.cell_depth += 1
                self.parts.append(" | ")
            elif tag == "a":
                self.href_stack.append((dict(attrs).get("href") or "", len(self.parts)))
            elif tag == "img":
                src = dict(attrs).get("src") or ""
                if src and src not in self.images:
                    self.images.append(src)

        def handle_endtag(self, tag):
            if tag in self.SKIP:
                self.skip_depth = max(0, self.skip_depth - 1)
                return
            if self.skip_depth:
                return
            if tag in ("td", "th"):
                self.cell_depth = max(0, self.cell_depth - 1)
            elif tag == "a" and self.href_stack:
                href, start = self.href_stack.pop()
                target = href.replace("mailto:", "")
                anchor_text = "".join(self.parts[start:]).strip().rstrip("/")
                is_image = target.lower().split("?")[0].endswith((".webp", ".png", ".jpg", ".jpeg", ".gif", ".svg"))
                if (
                    href
                    and not is_image
                    and not href.startswith(("#", "javascript:"))
                    and anchor_text != target.rstrip("/")
                ):
                    self.parts.append(f" ({target})")
            if tag in self.BLOCK:
                self._block_break()

        def handle_data(self, data):
            if not self.skip_depth:
                self.parts.append(data)

    @classmethod
    def extract(cls, raw_html: str):
        """Returns (clean_text, image_urls) for a piece of WordPress HTML."""
        parser = cls._TextExtractor()
        parser.feed(raw_html or "")
        parser.close()
        text = "".join(parser.parts).replace("\xa0", " ")
        lines = (" ".join(line.split()) for line in text.splitlines())
        return "\n".join(line for line in lines if line), parser.images

    @classmethod
    def html_to_text(cls, raw_html: str) -> str:
        return cls.extract(raw_html)[0]


    class _PeopleParser(HTMLParser):
        """Reads Elementor team-member widgets (<h4> = name, <span> = role) and h2/h3 section headings."""

        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.people, self.events = [], []
            self.mode, self.buf, self.info_depth, self.cur = None, [], 0, None

        def handle_starttag(self, tag, attrs):
            cls = dict(attrs).get("class") or ""
            if tag in ("h2", "h3") and "elementor-heading-title" in cls:
                self.mode, self.buf = tag, []
            elif tag == "div" and "team-info" in cls.split():
                self.info_depth, self.cur = 1, {"name": "", "role": ""}
            elif self.info_depth:
                if tag == "div":
                    self.info_depth += 1
                if tag in ("h4", "span"):
                    self.mode, self.buf = tag, []

        def handle_endtag(self, tag):
            text = " ".join("".join(self.buf).split())
            if self.mode in ("h2", "h3") and tag == self.mode:
                self.events.append(("heading", tag, text))
                self.mode = None
            elif self.info_depth:
                if self.mode == tag == "h4":
                    self.cur["name"] = text
                    self.mode = None
                elif self.mode == tag == "span":
                    self.cur["role"] = text
                    self.mode = None
                elif tag == "div":
                    self.info_depth -= 1
                    if self.info_depth == 0:
                        self.events.append(("person", "", self.cur))
                        self.people.append(self.cur)
                        self.cur = None

        def handle_data(self, data):
            if self.mode:
                self.buf.append(data)

    ROLE_ABBREVIATIONS = {
        "chief executive officer": "Chief Executive Officer (CEO)",
        "chief operating officer": "Chief Operating Officer (COO)",
        "chief product officer": "Chief Product Officer (CPO)",
        "chief technology officer": "Chief Technology Officer (CTO)",
        "chief financial officer": "Chief Financial Officer (CFO)",
        "human resource manager": "Human Resource Manager (HR Manager)",
    }
    NO_NAME = "(name not listed on the website)"

    @classmethod
    def people_directory(cls, raw_html: str, page_title: str):
        """Turns a team-member page into one self-contained line per person, plus counts. None if not a directory."""
        parser = cls._PeopleParser()
        parser.feed(raw_html or "")
        parser.close()
        if len(parser.people) < 3:
            return None
        title, dept, unit = page_title, None, None
        records, seen, duplicates = [], set(), 0
        for kind, tag, value in parser.events:
            if kind == "heading":
                if tag == "h2":
                    title = value or title
                elif "unit" in value.lower():
                    unit = value
                else:
                    dept, unit = value, None
                continue
            role = value["role"]
            role = cls.ROLE_ABBREVIATIONS.get(role.lower(), role)
            name = value["name"] or cls.NO_NAME
            key = (name.lower(), role.lower(), dept, unit)
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            records.append({"name": name, "role": role, "dept": dept, "unit": unit})

        named = [r for r in records if r["name"] != cls.NO_NAME]
        unnamed = [r for r in records if r["name"] == cls.NO_NAME]
        # Positions without a name are kept out of the people lists and listed once at the end,
        # so "(name not listed)" never sits right next to a real person (e.g. COO next to CEO).
        groups = {}
        for r in named:
            label = r["unit"] or r["dept"] or title
            if r["unit"] and r["dept"]:
                label = f"{r['unit']} (part of {r['dept']})"
            groups.setdefault(label, []).append(r)

        # Same name listed more than once (e.g. two people called Jane Doe): mark every entry,
        # so whichever chunk the search returns, the model sees that there is more than one.
        by_name = {}
        for r in named:
            by_name.setdefault(r["name"].lower(), []).append(r)

        def where(r):
            return ", ".join(x for x in (r["role"], r["unit"] or r["dept"]) if x)

        def same_name_note(r):
            others = [o for o in by_name.get(r["name"].lower(), []) if o is not r]
            if not others:
                return ""
            return (f" (note: {len(others) + 1} different entries share the name {r['name']}; "
                    f"the other: " + "; ".join(where(o) for o in others) + ")")

        lines = [
            f"Directory: {title}",
            f"People listed on this page: {len(named)}"
            + (f" (plus {len(records) - len(named)} position(s) with no name listed)" if len(records) > len(named) else ""),
            "",
            "By group:",
        ]
        for label, members in groups.items():
            people = ", ".join(
                f"{m['name']} ({m['role']}" + ("; same name as another entry" if same_name_note(m) else "") + ")"
                for m in members
            )
            lines.append(f"- {label}: {len(members)} people: {people}")
        lines += ["", "One line per person (name | role | unit | department):"]
        for r in named:
            parts = [r["name"], r["role"]] + [x for x in (r["unit"], r["dept"] or title) if x]
            lines.append("- " + " | ".join(parts) + same_name_note(r))
        if unnamed:
            lines += ["", "Positions listed on this page without a person's name: "
                      + ", ".join(r["role"] for r in unnamed) + "."]
        same_names = [v[0]["name"] for v in by_name.values() if len(v) > 1]
        stats = {"title": title, "records": records, "groups": {k: len(v) for k, v in groups.items()},
                 "duplicates": duplicates, "same_names": same_names}
        return "\n".join(lines), stats

    @classmethod
    def directory_summary(cls, directories: list, site: str):
        """One document with totals and key roles across all directory pages, computed in code."""
        lines = [
            "Summary of the people directories on the website (counts computed from the pages).",
            "Each person below has the website page where they are listed. Link to that page, not to this summary.",
            "",
        ]
        employees, leaders = set(), {}
        # Board pages last: someone on both the Management and the Board page is linked to Management first.
        ordered = sorted(directories, key=lambda d: "board" in d[1]["title"].lower())
        for url, st in ordered:
            named = [r for r in st["records"] if r["name"] != cls.NO_NAME]
            lines.append(f"{st['title']} page: {url} ({len(named)} people listed)")
            for label, n in st["groups"].items():
                lines.append(f"  - {label}: {n}")
            is_board = "board" in st["title"].lower()
            for r in st["records"]:
                if r["name"] != cls.NO_NAME and not is_board:
                    employees.add((r["name"].lower(), r["role"].lower()))
                if re.search(r"\b(chief|chairman|company secretary|head|lead|manager)\b", r["role"], re.IGNORECASE):
                    entry = leaders.setdefault((r["role"].lower(), r["name"].lower()),
                                               {"role": r["role"], "name": r["name"], "pages": []})
                    if (st["title"], url) not in entry["pages"]:
                        entry["pages"].append((st["title"], url))
            lines.append("")
        lines.append(
            f"Total employees listed on the website (Staff + Management pages, each person counted once): {len(employees)}."
        )
        lines.append("Board directors are not counted as employees.")
        # Plain sentences ("X is the CEO") are easier for a small model than "role: name | page" rows.
        lines += ["", "Key roles (who holds each role, and the page where they are listed):"]
        vacant = []
        for e in leaders.values():
            (first_title, first_url), also = e["pages"][0], e["pages"][1:]
            if e["name"] == cls.NO_NAME:
                vacant.append(f"{e['role']} ({first_title} page: {first_url})")
                continue
            line = f"- {e['name']} is the {e['role']}. Listed on the {first_title} page: {first_url}"
            if also:
                line += " (also on the " + ", ".join(f"{t} page: {u}" for t, u in also) + ")"
            lines.append(line)
        if vacant:
            lines += ["", "Roles shown on the website without a person's name: " + "; ".join(vacant) + "."]
        text = "\n".join(lines)
        url = f"{site}/"
        return {
            "text": f"Title: People Directory Summary\nURL: {url}\n\n{text}",
            "title": "People Directory Summary",
            "url": url,
            "doc_id": "directory-summary",
            "content_type": "directory",
            "modified_gmt": "",
            "published": "",
        }

    @staticmethod
    def _parse_supplement(raw: str) -> list:
        docs = []
        blocks, current = [], []
        for line in raw.splitlines():
            if line.strip() == "---":
                blocks.append(current)
                current = []
            else:
                current.append(line)
        blocks.append(current)
        for i, block in enumerate(blocks):
            text = "\n".join(block).strip()
            if not text:
                continue
            title, url = f"Supplement {i + 1}", ""
            for line in text.splitlines()[:3]:
                if line.lower().startswith("title:"):
                    title = line.split(":", 1)[1].strip()
                elif line.lower().startswith("url:"):
                    url = line.split(":", 1)[1].strip()
            slug = "".join(ch if ch.isalnum() else "-" for ch in title.lower()).strip("-")
            docs.append(
                {
                    "text": text,
                    "title": title,
                    "url": url,
                    "doc_id": f"manual-{slug}",
                    "content_type": "manual",
                    "modified_gmt": "",
                    "published": "",
                }
            )
        return docs

    def _get_json(self, url: str):
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "Website-Chatbot-Sync/1.0", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                total_pages = int(response.headers.get("X-WP-TotalPages") or 1)
                return json.loads(response.read().decode("utf-8")), total_pages
        except urllib.error.HTTPError as err:
            raise ValueError(f"WordPress API returned HTTP {err.code} for {url}") from err
        except urllib.error.URLError as err:
            raise ValueError(f"Could not reach {url}: {err.reason}") from err

    def build_documents(self) -> DataFrame:
        site = self.site_url.strip().rstrip("/")
        content_types = [c.strip() for c in self.content_types.split(",") if c.strip()]
        fields = "id,title,content,link,date,modified,modified_gmt"

        patterns = [p.strip().lower() for p in (self.exclude_patterns or "").split(",") if p.strip()]
        rows, empty, image_only, excluded, directories = [], [], [], [], []
        for content_type in content_types:
            page, total_pages = 1, 1
            while page <= total_pages:
                url = f"{site}/wp-json/wp/v2/{content_type}?per_page=100&page={page}&_fields={fields}"
                items, total_pages = self._get_json(url)
                for item in items:
                    title = html.unescape(item.get("title", {}).get("rendered", "")).strip()
                    link = item.get("link", "")
                    haystack = f"{title} {link}".lower()
                    if any(p in haystack for p in patterns):
                        excluded.append(title)
                        continue
                    raw_html = item.get("content", {}).get("rendered", "")
                    directory = self.people_directory(raw_html, title)
                    if directory:
                        body, stats = directory
                        images = []
                        directories.append((item.get("link", ""), stats))
                    else:
                        body, images = self.extract(raw_html)
                    if len(body) < self.min_chars:
                        if images:
                            image_only.append(f"{title} | {link}\n    images: " + ", ".join(images))
                        else:
                            empty.append(f"{title} | {link}")
                        continue
                    published = (item.get("date") or "")[:10]
                    updated = (item.get("modified") or "")[:10]
                    rows.append(
                        {
                            "text": (
                                f"Title: {title}\nURL: {link}\n"
                                f"Published: {published}\nLast updated: {updated}\n\n{body}"
                            ),
                            "title": title,
                            "url": link,
                            "doc_id": f"{content_type}-{item['id']}",
                            "content_type": content_type,
                            "modified_gmt": item.get("modified_gmt", ""),
                            "published": published,
                        }
                    )
                page += 1

        manual = self._parse_supplement(self.supplement or "")
        rows.extend(manual)
        if directories:
            rows.append(self.directory_summary(directories, site))

        summary = (
            f"{len(rows)} documents kept ({len(manual)} from supplement) | {len(excluded)} excluded by pattern | "
            f"{len(image_only)} image-only | {len(empty)} empty | {len(directories)} people directories"
        )
        report = "\n".join(
            [summary, "", "IMAGE-ONLY pages (content is a picture, text not readable):"]
            + [f"- {x}" for x in image_only]
            + ["", "EMPTY pages (no text, no images):"]
            + [f"- {x}" for x in empty]
            + ["", "PEOPLE DIRECTORIES (parsed from team-member blocks):"]
            + [
                f"- {st['title']}: {len(st['records'])} entries"
                + (f", {st['duplicates']} exact duplicate(s) skipped" if st["duplicates"] else "")
                + (f", same name listed more than once: {', '.join(st['same_names'])}" if st["same_names"] else "")
                for _, st in directories
            ]
        )
        self.log(report)
        self.status = summary
        return DataFrame(rows)
