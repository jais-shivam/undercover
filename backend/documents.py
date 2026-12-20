"""Search the policy wording and claims manual by numbered section."""

import re
from typing import Literal

from sqlalchemy.engine import Connection

from backend import records

HEADING = re.compile(r"^## (\d+)\. (.+)$", re.MULTILINE)
DocumentName = Literal["wording", "manual"]
TITLES: dict[DocumentName, str] = {
    "wording": "Policy Wording",
    "manual": "Claims Manual",
}


def text_of(conn: Connection, document: DocumentName) -> str:
    """Return the stored text of one document."""
    return records.reference(conn, document)


def sections(conn: Connection, document: DocumentName) -> list[dict]:
    """Split a document into its numbered sections."""
    text = text_of(conn, document)
    headings = list(HEADING.finditer(text))
    ends = [heading.start() for heading in headings[1:]] + [len(text)]
    return [
        {
            "document": document,
            "document_title": TITLES[document],
            "number": int(heading.group(1)),
            "title": heading.group(2).strip(),
            "text": text[heading.end() : end].strip(),
        }
        for heading, end in zip(headings, ends, strict=True)
    ]


def section(conn: Connection, document: DocumentName, number: int) -> dict:
    """Return one numbered section, or raise a 404."""
    for item in sections(conn, document):
        if item["number"] == number:
            return item
    raise KeyError(number)


def search(conn: Connection, query: str) -> list[dict]:
    """Find sections whose title or text mentions the query, ignoring case."""
    wanted = query.casefold()
    matches = []
    for document in TITLES:
        for item in sections(conn, document):
            paragraphs = re.split(r"\n\s*\n", item["text"])
            excerpts = [p for p in paragraphs if wanted in p.casefold()]
            if excerpts or wanted in item["title"].casefold():
                matches.append(
                    {
                        "document": document,
                        "number": item["number"],
                        "title": item["title"],
                        "excerpts": excerpts,
                    }
                )
    return matches
