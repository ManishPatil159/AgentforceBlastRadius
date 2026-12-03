"""Deterministic, base64-aware scrub of retrieved agent metadata (DECISIONS D-024).

One implementation of decode, replace and re-encode, used by
``scripts/scrub_sample.py``, the fixture builder and, from Milestone 2,
``--redact``. Standard library only.

Every edit is made in place on the text. XML, JSON and Agent Script are never
re-serialized, so a file that needs no change stays byte-identical.

The input is untrusted org metadata: it is only searched and rewritten, never
executed or interpreted.
"""

from __future__ import annotations

import base64
import binascii
import html
import json
import re
import urllib.parse
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

PLACEHOLDER_USERNAME = "agent-user@example.invalid"

# Variables the platform generates when it compiles Agent Script. Their
# descriptions are Salesforce's text, and the Agent Script can't change them.
PLATFORM_VARIABLE_PREFIX = "AgentScriptInternal_"
PLATFORM_VARIABLE_PLACEHOLDER = "Placeholder description of a platform-generated variable."

# Local tool folders. They hold org data, are gitignored and are never committed.
SKIPPED_DIRECTORIES = frozenset({".sf", ".sfdx", ".localdevserver", "__pycache__"})

_BASE64_TEXT = re.compile(r"[A-Za-z0-9+/]+={0,2}")
_EMBEDDED_BASE64 = re.compile(r"[A-Za-z0-9+/]{24,}={0,2}")
# Any 15- or 18-character Salesforce record ID: a 3-character key prefix, a 2-character
# instance code, a reserved "0", a 9-character record number and an optional checksum.
# Underscores count as separators, so a suffix like "Topic_<record ID>" matches.
_RECORD_ID = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z0-9]{5}0[A-Za-z0-9]{9}(?:[A-Za-z0-9]{3})?(?![A-Za-z0-9])"
)
# The documented made-up IDs: real key prefix, nine zeros, a 3-digit number and an
# optional checksum (scripts/build_fixtures.py synthetic_id, tests/test_fixtures.py).
FAKE_ID = re.compile(r"[A-Za-z0-9]{3}0{9}[0-9]{3}(?:[A-Z0-5]{3})?")
_ORG_ID = re.compile(r"(?<![A-Za-z0-9])00[Dd](?!0{12})[A-Za-z0-9]{12}")
# Starts only at the beginning of a run of address characters, and never backtracks,
# so a long run without "@" costs linear time.
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]++@[A-Za-z0-9-]++(?:\.[A-Za-z0-9-]++)++")
_PLACEHOLDER_DOMAINS = ("example.com", "example.net", "example.org")
_PLACEHOLDER_TLDS = (".example", ".invalid")


class ScrubError(Exception):
    """The scrub can't guarantee a clean result. Nothing should be written."""


# Files the committed sample leaves out. This is a rule of the sample scrub only:
# ``--redact`` and the fixtures don't use it.
EXCLUSION_PATTERN = "genAiPlannerBundles/*/localActions/*/*/{input,output}/schema.json"
EXCLUSION_REASON = (
    "action schema file: its path in the sample would exceed the 160-character limit (D-026)"
)
_EXCLUDED_FILE = re.compile(
    r"(?:^|/)genAiPlannerBundles/[^/]+/localActions/[^/]+/[^/]+/(?:input|output)/schema\.json$"
)


def is_excluded_from_sample(path: str) -> bool:
    """Whether a relative POSIX path is left out of the committed sample."""
    return _EXCLUDED_FILE.search(path) is not None


def format_exclusions(paths: Sequence[str]) -> str:
    """The exclusion rule and every file it matched, as part of the scrub log."""
    lines = [
        f"Exclusion rule: `{EXCLUSION_PATTERN}`",
        f"Reason: {EXCLUSION_REASON}.",
        f"Files excluded: {len(paths)}",
    ]
    return "\n".join(lines + [f"- `{path}`" for path in sorted(paths)])


# ---------------------------------------------------------------------------
# Documents, decoded and re-encoded
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EncodedLayout:
    """How a base64 file was laid out as retrieved."""

    line_width: int | None
    newline: str
    trailing_newline: bool


@dataclass
class Document:
    """One file. ``text`` is the decoded content; ``layout`` is set if it was base64."""

    path: str
    text: str
    layout: EncodedLayout | None = None

    @property
    def encoded(self) -> bool:
        """True if the file was base64 when read."""
        return self.layout is not None

    @classmethod
    def from_bytes(cls, path: str, data: bytes) -> Document:
        """Read a file, decoding base64 content and remembering its layout."""
        try:
            raw = data.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ScrubError(f"{path}: not UTF-8 text, so it can't be checked") from error

        compact = raw.replace("\r", "").replace("\n", "")
        if len(compact) < 16 or len(compact) % 4 or not _BASE64_TEXT.fullmatch(compact):
            return cls(path, raw)
        try:
            text = base64.b64decode(compact, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError) as error:
            raise ScrubError(
                f"{path}: looks like base64 but doesn't decode to UTF-8 text, "
                "so it can't be checked"
            ) from error

        newline = "\r\n" if "\r\n" in raw else "\n"
        lines = raw.split(newline)
        trailing = len(lines) > 1 and lines[-1] == ""
        if trailing:
            lines.pop()
        width = len(lines[0]) if len(lines) > 1 else None
        document = cls(path, text, EncodedLayout(width, newline, trailing))
        if document.to_bytes() != data:
            raise ScrubError(f"{path}: base64 layout can't be reproduced exactly")
        return document

    def to_bytes(self) -> bytes:
        """The file's bytes, re-encoded in the layout it was read in."""
        if self.layout is None:
            return self.text.encode("utf-8")
        encoded = base64.b64encode(self.text.encode("utf-8")).decode("ascii")
        if self.layout.line_width is not None:
            width = self.layout.line_width
            encoded = self.layout.newline.join(
                encoded[i : i + width] for i in range(0, len(encoded), width)
            )
        if self.layout.trailing_newline:
            encoded += self.layout.newline
        return encoded.encode("ascii")


def load_tree(root: Path) -> list[Document]:
    """Every file under ``root``, sorted by its relative POSIX path."""
    if not root.is_dir():
        raise ScrubError(f"{root}: not a directory")
    paths: list[tuple[str, Path]] = []
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if SKIPPED_DIRECTORIES.intersection(relative.parts):
            continue
        if path.is_symlink():
            raise ScrubError(f"{relative.as_posix()}: symbolic links aren't supported")
        if path.is_file():
            paths.append((relative.as_posix(), path))
    if not paths:
        raise ScrubError(f"{root}: no files to scrub")
    return [Document.from_bytes(name, path.read_bytes()) for name, path in sorted(paths)]


# ---------------------------------------------------------------------------
# Locating values, without re-serializing anything
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Span:
    """A value's raw position in a document's text, with a readable field name."""

    field: str
    start: int
    end: int


@dataclass
class Element:
    """An XML element's tag and character offsets in its source."""

    tag: str
    start: int
    inner_start: int
    inner_end: int = -1
    end: int = -1
    children: list[Element] = field(default_factory=list)

    def child(self, tag: str) -> Element | None:
        """The first child with this tag, or None."""
        return next((c for c in self.children if c.tag == tag), None)

    def value(self, source: str) -> str:
        """The element's text, unescaped."""
        return html.unescape(source[self.inner_start : self.inner_end])


_XML_TOKEN = re.compile(
    r"<!--.*?-->|<\?.*?\?>|<(?P<close>/)?(?P<tag>[A-Za-z_][\w.:-]*)(?:\s[^<>]*?)?(?P<empty>/)?>",
    re.DOTALL,
)


def parse_xml(source: str, path: str) -> Element:
    """Element positions for platform-generated metadata XML.

    DTDs and CDATA sections are refused rather than half understood.
    """
    if "<!DOCTYPE" in source or "<![CDATA[" in source:
        raise ScrubError(f"{path}: DOCTYPE and CDATA aren't supported")
    # An unterminated comment or processing instruction would make every later
    # "<!--" or "<?" scan to the end of the text; refuse it first, in linear time.
    for opening, closing in (("<!--", "-->"), ("<?", "?>")):
        last = source.rfind(opening)
        if last != -1 and source.find(closing, last + len(opening)) == -1:
            raise ScrubError(f"{path}: unterminated {opening}")
    top = Element("", 0, 0)
    stack = [top]
    for token in _XML_TOKEN.finditer(source):
        tag = token.group("tag")
        if tag is None:
            continue
        if token.group("close"):
            element = stack.pop()
            if not stack or element.tag != tag:
                raise ScrubError(f"{path}: unbalanced XML at </{tag}>")
            element.inner_end, element.end = token.start(), token.end()
            continue
        element = Element(tag, token.start(), token.end())
        stack[-1].children.append(element)
        if token.group("empty"):
            element.inner_end = element.end = token.end()
        else:
            stack.append(element)
    if len(stack) != 1 or len(top.children) != 1:
        raise ScrubError(f"{path}: unbalanced XML")
    return top.children[0]


def _block_name(element: Element, source: str) -> str:
    for tag in ("localDeveloperName", "developerName"):
        name = element.child(tag)
        if name is not None:
            return f"{element.tag}[{name.value(source)}]"
    return element.tag


def xml_spans(source: str, path: str) -> Iterator[Span]:
    """Text of every leaf element, named like ``localTopics[CaseManagement]/description``."""

    def walk(element: Element, trail: list[str]) -> Iterator[Span]:
        if not element.children:
            yield Span("/".join([*trail, element.tag]), element.inner_start, element.inner_end)
            return
        for child in element.children:
            yield from walk(child, [*trail, _block_name(element, source)])

    for child in parse_xml(source, path).children:
        yield from walk(child, [])


_JSON_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[{}\[\]:,]|[^\s{}\[\]:,"]+')


def json_spans(source: str, path: str) -> Iterator[Span]:
    """Every string value (not key), named like ``properties.caseComment.description``.

    The span includes the quotes.
    """
    try:
        json.loads(source)
    except ValueError as error:
        raise ScrubError(f"{path}: invalid JSON") from error

    stack: list[_Frame] = []
    for token in _JSON_TOKEN.finditer(source):
        value = token.group()
        if value.startswith('"') and not (stack and stack[-1].expecting_key):
            yield Span(_json_name(stack), token.start(), token.end())
        else:
            _json_step(stack, value)


@dataclass
class _Frame:
    """One open JSON object or array while :func:`json_spans` walks the tokens."""

    kind: str
    key: str | int
    expecting_key: bool


def _json_name(stack: list[_Frame]) -> str:
    parts = "".join(f"[{f.key}]" if f.kind == "[" else f".{f.key}" for f in stack)
    return parts.lstrip(".")


def _json_step(stack: list[_Frame], value: str) -> None:
    """Track nesting, array indexes and object keys for one token that isn't a value string."""
    if value in "{[":
        stack.append(_Frame(value, 0 if value == "[" else "", value == "{"))
    elif value in "}]":
        stack.pop()
    elif value == "," and isinstance(stack[-1].key, int):
        stack[-1].key += 1
    elif value == ",":
        stack[-1].expecting_key = True
    elif value.startswith('"'):
        stack[-1].key = json.loads(value)
        stack[-1].expecting_key = False


def agent_script_key(line: str) -> str:
    """The key an Agent Script line starts with, or ``|`` for a text block line."""
    stripped = line.strip()
    if stripped.startswith("|"):
        return "|"
    return stripped.split(":", 1)[0].strip().strip('"')


# A line that really starts with a key: "key: ...", "subagent Name:".
_SCRIPT_KEY_LINE = re.compile(r'(?:(?:start_agent|subagent) \w+|"?\w+"?):(?:\s|$)')


def agent_script_fields(source: str) -> Iterator[tuple[Span, str]]:
    """Every non-blank line, named by its indentation path, with the line's own text.

    Names go into the replacement log, so they are built from keys only. A line of
    free text is named ``text`` or ``|``, never after its own words: it may hold
    text that must not be republished.
    """
    parents: list[tuple[int, str]] = []
    text_indent: int | None = None  # lines indented past this belong to a text block
    offset = 0
    for line in source.splitlines(keepends=True):
        content = line.rstrip("\r\n")
        stripped = content.strip()
        if stripped:
            indent = len(content) - len(content.lstrip(" "))
            while parents and parents[-1][0] >= indent:
                parents.pop()
            if text_indent is not None and indent <= text_indent:
                text_indent = None
            if stripped.startswith("|"):
                key = "|"
            elif text_indent is None and _SCRIPT_KEY_LINE.match(stripped):
                key = agent_script_key(content)
            else:
                key = "text"
            if text_indent is None and (stripped.startswith("|") or stripped.endswith(": |")):
                text_indent = indent
            dotted = ".".join([*(k for _, k in parents), key])
            yield Span(dotted, offset, offset + len(content)), content
            parents.append((indent, key))
        offset += len(line)


def _field_spans(document: Document) -> list[Span]:
    start = document.text.lstrip("\ufeff \t\r\n")[:1]
    if start == "<":
        return list(xml_spans(document.text, document.path))
    if start in ("{", "["):
        return list(json_spans(document.text, document.path))
    if document.path.endswith(".agent"):
        return [span for span, _ in agent_script_fields(document.text)]
    return []


def field_at(spans: Sequence[Span], text: str, start: int, end: int) -> str:
    """The name of the first value that ``text[start:end]`` touches."""
    for span in spans:
        if span.start < end and start < span.end:
            return span.field
    return f"line {text.count(chr(10), 0, start) + 1}"


# ---------------------------------------------------------------------------
# Replacement log
# ---------------------------------------------------------------------------


@dataclass(frozen=True, order=True)
class LogEntry:
    """One replacement. It never records the old value."""

    file: str
    field: str
    reason: str


def log_entry(document: Document, field_name: str, reason: str) -> LogEntry:
    """A log entry, marked when the file was base64."""
    if document.encoded:
        field_name = f"(base64) {field_name}"
    return LogEntry(document.path, field_name, reason)


def format_log(entries: Iterable[LogEntry]) -> str:
    """A Markdown table: one row per distinct replacement, sorted."""
    counts = Counter(entries)
    if not counts:
        return "No replacements."

    def cell(value: str) -> str:
        return value.replace("|", "\\|")

    rows = ["| File | Field | Reason |", "|---|---|---|"]
    for entry in sorted(counts):
        times = f" (x{counts[entry]})" if counts[entry] > 1 else ""
        rows.append(f"| {cell(entry.file)} | {cell(entry.field)}{times} | {cell(entry.reason)} |")
    return "\n".join(rows)


def replace_spans(document: Document, edits: Iterable[tuple[int, int, str]]) -> None:
    """Apply non-overlapping ``(start, end, new_text)`` edits."""
    previous_start = len(document.text) + 1
    for start, end, new in sorted(edits, reverse=True):
        if end > previous_start:
            raise ScrubError(f"{document.path}: overlapping replacements")
        document.text = document.text[:start] + new + document.text[end:]
        previous_start = start


def replace_values(
    document: Document, replacements: Sequence[tuple[str, str, str]]
) -> list[LogEntry]:
    """Replace each ``(old, new, reason)``, ignoring case, wherever it occurs."""
    entries: list[LogEntry] = []
    for old, new, reason in replacements:
        matches = [
            m for m in re.finditer(re.escape(old), document.text, re.IGNORECASE) if m.group() != new
        ]
        if not matches:
            continue
        spans = _field_spans(document)
        entries += [
            log_entry(document, field_at(spans, document.text, m.start(), m.end()), reason)
            for m in matches
        ]
        replace_spans(document, [(m.start(), m.end(), new) for m in matches])
    return entries


# ---------------------------------------------------------------------------
# The sample scrub
# ---------------------------------------------------------------------------

_AGENT_USER_IN_SCRIPT = re.compile(
    r'^[ \t]*default_agent_user:[ \t]*"?([^"\r\n]*?)"?[ \t]*$', re.MULTILINE
)


def discover_agent_usernames(documents: Sequence[Document]) -> list[str]:
    """Agent usernames, read from the fields that hold them, never from a configured list.

    Sources: ``Bot.botUser``, Agent Script ``default_agent_user`` (including the
    base64 copy), and ``records/User.json``, which holds agent users only.
    """
    found: dict[str, str] = {}
    for document in documents:
        values: list[str] = []
        if document.path.endswith(".bot-meta.xml"):
            root = parse_xml(document.text, document.path)
            values += [c.value(document.text) for c in root.children if c.tag == "botUser"]
        if document.path.endswith(".agent"):
            values += _AGENT_USER_IN_SCRIPT.findall(document.text)
        if document.path.endswith("records/User.json"):
            values += [
                json.loads(document.text[s.start : s.end])
                for s in json_spans(document.text, document.path)
                if s.field.endswith(".Username") or s.field == "Username"
            ]
        for value in values:
            username = value.strip()
            if username and username.lower() != PLACEHOLDER_USERNAME:
                found.setdefault(username.lower(), username)
    return [found[key] for key in sorted(found)]


def _platform_variables(document: Document) -> Iterator[tuple[str, Element]]:
    """``(developerName, description element)`` of each platform-generated variable."""
    if not document.path.endswith(".botVersion-meta.xml"):
        return
    root = parse_xml(document.text, document.path)
    for block in root.children:
        name = block.child("developerName")
        description = block.child("description")
        if block.tag != "conversationVariables" or name is None or description is None:
            continue
        developer_name = name.value(document.text)
        if developer_name.startswith(PLATFORM_VARIABLE_PREFIX):
            yield developer_name, description


def replace_platform_variable_descriptions(document: Document) -> list[LogEntry]:
    """Replace the descriptions of the platform-generated ``AgentScriptInternal_*`` variables."""
    entries: list[LogEntry] = []
    edits: list[tuple[int, int, str]] = []
    for developer_name, description in _platform_variables(document):
        if description.value(document.text) == PLATFORM_VARIABLE_PLACEHOLDER:
            continue
        edits.append(
            (description.inner_start, description.inner_end, PLATFORM_VARIABLE_PLACEHOLDER)
        )
        entries.append(
            log_entry(
                document,
                f"conversationVariables[{developer_name}]/description",
                "platform-generated description (Salesforce text) -> neutral placeholder",
            )
        )
    replace_spans(document, edits)
    return entries


CHECKSUM_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"


def id_checksum(id15: str) -> str:
    """The 3 characters that turn a 15-character record ID into the 18-character form.

    One character per group of five: bit *i* is set when character *i* of the
    group is an upper-case letter (SOURCES C23).
    """
    if not re.fullmatch(r"[A-Za-z0-9]{15}", id15):
        raise ValueError("a record ID has 15 letters or digits before its checksum")
    return "".join(
        CHECKSUM_ALPHABET[sum(1 << i for i, c in enumerate(id15[start : start + 5]) if c.isupper())]
        for start in (0, 5, 10)
    )


def _real_ids(text: str) -> Iterator[re.Match[str]]:
    for match in _RECORD_ID.finditer(text):
        if _is_record_id(match.group()) and not FAKE_ID.fullmatch(match.group()):
            yield match


def replace_record_ids(documents: Sequence[Document]) -> list[LogEntry]:
    """Replace every record ID that isn't a documented fake with a made-up one.

    The same ID gets the same replacement in every file, in its 15- and 18-character
    forms: the real key prefix, nine zeros, a number per prefix, and a valid checksum.
    """
    fakes: dict[str, str] = {}
    numbers: Counter[str] = Counter()
    for document in documents:
        for match in [*_real_ids(document.path), *_real_ids(document.text)]:
            key = match.group()[:15]
            if key not in fakes:
                numbers[key[:3]] += 1
                if numbers[key[:3]] > 999:
                    raise ScrubError(f"more than 999 record IDs with key prefix {key[:3]}")
                fakes[key] = f"{key[:3]}{numbers[key[:3]]:012d}"
    entries: list[LogEntry] = []

    def made_up(match: re.Match[str]) -> str:
        fake = fakes[match.group()[:15]]
        return fake + id_checksum(fake) if len(match.group()) == 18 else fake

    for document in documents:
        renamed = _RECORD_ID.sub(
            lambda m: made_up(m) if m.group()[:15] in fakes else m.group(), document.path
        )
        if renamed != document.path:
            entries.append(LogEntry(document.path, "(file path)", "record ID -> made-up ID"))
            document.path = renamed
        matches = list(_real_ids(document.text))
        if not matches:
            continue
        spans = _field_spans(document)
        entries += [
            log_entry(
                document,
                field_at(spans, document.text, m.start(), m.end()),
                "record ID -> made-up ID",
            )
            for m in matches
        ]
        edits = []
        for m in matches:
            fake = fakes[m.group()[:15]]
            edits.append(
                (m.start(), m.end(), fake + id_checksum(fake) if len(m.group()) == 18 else fake)
            )
        replace_spans(document, edits)
    return entries


def scrub_documents(documents: Sequence[Document]) -> list[LogEntry]:
    """Scrub in place and return the log. Call :func:`verify` before writing anything."""
    usernames = discover_agent_usernames(documents)
    if len(usernames) > 1:
        raise ScrubError(
            f"found {len(usernames)} different agent usernames. One placeholder would "
            "merge different identities, so the scrub supports only one."
        )
    entries: list[LogEntry] = []
    for document in documents:
        entries += replace_values(
            document,
            [(u, PLACEHOLDER_USERNAME, "agent username (embeds the org ID)") for u in usernames],
        )
        entries += replace_platform_variable_descriptions(document)
    entries += replace_record_ids(documents)
    return entries


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------


def _views(text: str, depth: int = 0) -> Iterator[str]:
    """The text as it is, and with each common encoding undone."""
    yield text
    unescaped = html.unescape(text)
    unescaped = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), unescaped)
    unescaped = urllib.parse.unquote(unescaped)
    if unescaped != text:
        yield unescaped
    if depth >= 2:
        return
    for token in _EMBEDDED_BASE64.findall(unescaped):
        body = token.rstrip("=")
        body = body[: len(body) - (len(body) % 4 == 1)]
        try:
            decoded = base64.b64decode(body + "=" * (-len(body) % 4)).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            continue
        yield from _views(decoded, depth + 1)


def text_views(text: str) -> Iterator[str]:
    """The text and every base64 payload decoded from it, for checks that read content."""
    yield from _views(text)


def _is_placeholder_address(address: str) -> bool:
    domain = address.rsplit("@", 1)[1].lower()
    return domain in _PLACEHOLDER_DOMAINS or domain.endswith(_PLACEHOLDER_TLDS)


def _mask(value: str) -> str:
    return f"{value[:3]}... ({len(value)} characters)"


def _is_record_id(token: str) -> bool:
    """A record ID has digits in its body; this keeps 15-letter words out."""
    return sum(c.isdigit() for c in token) >= 3


def find_identifiers(documents: Sequence[Document], forbidden: Sequence[str] = ()) -> list[str]:
    """Org IDs, record IDs that aren't documented fakes, non-placeholder addresses
    (so any username) and ``forbidden`` values.

    Checks decoded content and file paths. Found values are masked in the result.
    """
    problems: set[str] = set()
    for document in documents:
        where = document.path + (" (decoded base64)" if document.encoded else "")
        for text in (document.path, *_views(document.text)):
            for match in _ORG_ID.finditer(text):
                problems.add(f"{where}: org ID {_mask(match.group())}")
            for match in _RECORD_ID.finditer(text):
                if _is_record_id(match.group()) and not FAKE_ID.fullmatch(match.group()):
                    problems.add(f"{where}: record ID {_mask(match.group())}")
            for match in _EMAIL.finditer(text):
                if not _is_placeholder_address(match.group()):
                    problems.add(f"{where}: username or email address {_mask(match.group())}")
            lowered = text.lower()
            for value in forbidden:
                if value and value.lower() in lowered:
                    problems.add(f"{where}: forbidden value {_mask(value)}")
    return sorted(problems)


def verify(documents: Sequence[Document], forbidden: Sequence[str] = ()) -> None:
    """Fail if any identifier remains, or a platform description wasn't replaced."""
    problems = find_identifiers(documents, forbidden)
    for document in documents:
        problems += [
            f"{document.path}: description of {name} wasn't replaced"
            for name, description in _platform_variables(document)
            if description.value(document.text) != PLATFORM_VARIABLE_PLACEHOLDER
        ]
    if problems:
        raise ScrubError("identifiers or platform text remain:\n  " + "\n  ".join(problems))
