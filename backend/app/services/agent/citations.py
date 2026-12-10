"""Ground inline citations in the exact evidence offered for this model round."""

import re

_MARKUP = re.compile(r"`+|~{3,}|\[S([1-8])\]")
_PARTIAL_MARKER = re.compile(r"\[(?:S[1-8]?)?\Z")
_QUOTATION = re.compile(r"「([^「」]+)」\Z|“([^“”]+)”\Z")


def citation_markers(text):
    """Yield source markers in prose, skipping literal examples inside code spans."""
    delimiter = None
    for token in _MARKUP.finditer(text):
        if token[1]:
            if delimiter is None:
                yield token
        elif delimiter is None:
            delimiter = token[0]
        elif delimiter == token[0]:
            delimiter = None


def _supported(prefix, source):
    prefix = re.sub(r"(?:\[S[1-8]\][。.!！?？\s]*)+$", "", prefix.rstrip()).rstrip("。.!！?？ \t")
    quoted = _QUOTATION.search(prefix)
    # A verbatim sentence can also stand on its own without quotation marks.
    passage = (
        (quoted[1] or quoted[2]) if quoted else re.split(r"[。！？!?；;\n]", prefix)[-1].strip()
    )
    if not any(c.isalnum() for c in passage):
        return False
    fields = (
        source.content,
        source.title,
        source.activity_status,
        source.activity_location,
        source.activity_start_at,
        source.activity_end_at,
        source.registration_deadline_at,
        source.published_at,
    )
    values = [str(value) for value in fields if value is not None]
    if quoted:
        return any(passage in value for value in values)
    # A bare assertion must stand as a clause in the source. In particular, 有票
    # inside 没有票 is not evidence for the opposite assertion.
    boundary = r"[，,。.!！?？；;：:\n]"
    clause = re.compile(rf"(?:^|{boundary})\s*{re.escape(passage)}\s*(?:$|{boundary})")
    return any(clause.search(value) for value in values)


class CitationStream:
    def __init__(self, sources, prefix=""):
        self.sources = {source.rank: source for source in sources}
        self.pending = ""
        self.text = prefix

    def feed(self, chunk, *, final=False):
        chunk = self.pending + chunk
        self.pending = ""
        if not final and self.sources and (partial := _PARTIAL_MARKER.search(chunk)):
            self.pending = partial[0]
            chunk = chunk[: partial.start()]
        if "]" not in chunk or not self.sources:
            self.text += chunk
            return chunk, []

        # Include prior text for code delimiters and for quotes split across deltas.
        start = len(self.text)
        raw = self.text + chunk
        cursor = start
        parts = []
        used = []
        for token in citation_markers(raw):
            if token.start() < start:
                continue
            rank = int(token[1])
            source = self.sources.get(rank)
            if source is None:
                continue
            parts.append(raw[cursor : token.start()])
            if _supported(raw[: token.start()], source):
                parts.append(token[0])
                used.append(source)
            cursor = token.end()
        parts.append(raw[cursor:])
        delta = "".join(parts)
        self.text += delta
        return delta, used
