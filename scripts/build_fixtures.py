#!/usr/bin/env python3
"""Build the local-only real-format fixture ``fx/real/`` from the read-only recon retrieve.

    python -I scripts/build_fixtures.py [--recon out/m1-recon] [--out fx]

``fx/real/`` is one default topic of a Developer Edition retrieve, scrubbed and
trimmed, with the template's free text replaced by placeholders. It still holds the
Salesforce template's structure and names, so it is gitignored and never committed;
tests that need it skip when it is absent. The committed fixture is the fully
SYNTHETIC ``tests/fixtures/synth/``, built by ``scripts/build_synth_fixture.py``.

The folder names are short on purpose: the retrieved folder names inside them
take 151 characters, and no tracked path may exceed 160 (tests/test_paths.py).

Decoding, re-encoding, the identifier scrub and its checks come from
``blast_radius.scrub`` (D-024). This script adds trimming and placeholder text.
It writes nothing unless every check passes, and prints every replacement.

The input under ``out/`` is local-only and gitignored, so this script is rerun
only while that recon copy exists. The committed fixtures are its output.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from blast_radius import scrub

AGENT = "Sample_Service_Agent"
# The default topic the fixture keeps, and the start_agent block it hangs from.
TOPIC = "CaseManagement"
ROUTER = "agent_router"

PLANNER_DIR = f"genAiPlannerBundles/{AGENT}_v1"
AUTHORING = f"aiAuthoringBundles/{AGENT}_1/{AGENT}_1.agent"
DEFINITION = f"{PLANNER_DIR}/agentScript/{AGENT}_v1_definition.agent"
PLANNER = f"{PLANNER_DIR}/{AGENT}_v1.genAiPlannerBundle"
GRAPH = f"{PLANNER_DIR}/agentGraph/{AGENT}_v1_graph.json"
FIXED_FILES = [
    # The authoring script comes first: it numbers the placeholders.
    AUTHORING,
    DEFINITION,
    PLANNER,
    GRAPH,
    f"aiAuthoringBundles/{AGENT}_1/{AGENT}_1.bundle-meta.xml",
    f"bots/{AGENT}/{AGENT}.bot-meta.xml",
    f"bots/{AGENT}/v1.botVersion-meta.xml",
]

TEMPLATE_REASON = "template text -> placeholder"
XML_TEXT_TAGS = {"description", "progressIndicatorMessage", "message"}
XML_LABEL_TAGS = {"label", "masterLabel"}
SCRIPT_TEXT_KEYS = {"description", "progress_indicator_message", "welcome", "error", "instructions"}
SCRIPT_LABEL_KEYS = {"label", "agent_label"}
GRAPH_TEXT_KEYS = {
    "description",
    "instructions",
    "AgentScriptInternal_agent_instructions",
}
JSON_LABEL_KEYS = {"title", "label", "MasterLabel"}

ACTION_REFERENCE = re.compile(r"\{!@actions\.(\w+)\}")
TEMPLATE_TOKENS_ONLY = re.compile(r"(?:\{\{[^{}]*\}\}\s*)+")
PLACEHOLDER = re.compile(r"Placeholder text \d+\.(?: (?:\{!@actions\.\w+\}|\w+))*")
# Graph conditions such as "state.isVerified == True": code, not prose.
EXPRESSION = re.compile(r"[\w.]+ ?== ?(?:True|False|\"\w*\")")


class BuildError(Exception):
    pass


# ---------------------------------------------------------------------------
# Placeholders
# ---------------------------------------------------------------------------


class Placeholders:
    """The same original line gets the same placeholder in every file.

    Action references are structure, so they are kept in the form the file uses:
    ``{!@actions.X}`` in Agent Script, the bare name ``X`` in the agent graph.
    """

    def __init__(self) -> None:
        self.by_line: dict[str, tuple[int, list[str]]] = {}

    def line(self, text: str) -> str:
        stripped = text.strip()
        if (
            not stripped
            or stripped == "template::"
            or stripped == scrub.PLATFORM_VARIABLE_PLACEHOLDER
            or TEMPLATE_TOKENS_ONLY.fullmatch(stripped)
        ):
            return text
        key = " ".join(ACTION_REFERENCE.sub(r"\1", stripped).split())
        references = ACTION_REFERENCE.findall(stripped)
        number, names = self.by_line.setdefault(key, (len(self.by_line) + 1, references))
        kept = [f"{{!@actions.{name}}}" for name in references] if references else names
        indent = text[: len(text) - len(text.lstrip())]
        return indent + " ".join([f"Placeholder text {number}.", *kept])

    def block(self, text: str) -> str:
        return "\n".join(self.line(part) for part in text.split("\n"))


def is_placeholder_block(value: str) -> bool:
    for line in value.split("\n"):
        stripped = line.strip()
        if not (
            stripped in ("", "template::", scrub.PLATFORM_VARIABLE_PLACEHOLDER)
            or TEMPLATE_TOKENS_ONLY.fullmatch(stripped)
            or PLACEHOLDER.fullmatch(stripped)
        ):
            return False
    return True


# ---------------------------------------------------------------------------
# Trimming
# ---------------------------------------------------------------------------


def whole_lines(text: str, start: int, end: int) -> tuple[int, int]:
    """Widen an element's span to the full lines it occupies."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    return line_start, len(text) if line_end < 0 else line_end + 1


def local_topics(document: scrub.Document) -> dict[str, scrub.Element]:
    """``localDeveloperName`` -> ``localTopics`` element."""
    root = scrub.parse_xml(document.text, document.path)
    found: dict[str, scrub.Element] = {}
    for block in root.children:
        if block.tag == "localTopics":
            name = block.child("localDeveloperName")
            if name is None:
                raise BuildError(f"{document.path}: topic without localDeveloperName")
            found[name.value(document.text)] = block
    return found


def full_name(element: scrub.Element, text: str) -> str:
    name = element.child("fullName")
    if name is None:
        raise BuildError("element without fullName")
    return name.value(text)


def trim_planner(document: scrub.Document) -> None:
    topics = local_topics(document)
    kept = {full_name(topics[name], document.text) for name in (TOPIC, ROUTER)}
    root = scrub.parse_xml(document.text, document.path)
    edits: list[tuple[int, int, str]] = []
    for block in root.children:
        if block.tag == "localTopics":
            drop = full_name(block, document.text) not in kept
        elif block.tag == "localTopicLinks":
            link = block.child("genAiPluginName")
            drop = link is None or link.value(document.text) not in kept
        else:
            continue
        if drop:
            edits.append((*whole_lines(document.text, block.start, block.end), ""))
    scrub.replace_spans(document, edits)


def trim_agent_script(document: scrub.Document) -> None:
    """Keep the settings blocks, the router and the one topic.

    In the router, keep only the transition to that topic.
    """
    kept: list[str] = []
    top = section = ""
    skipping_transition = False
    for line in document.text.split("\n"):
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))
        if stripped and indent == 0:
            top, section = stripped, ""
        if top.startswith("subagent ") and top != f"subagent {TOPIC}:":
            continue
        if top == f"start_agent {ROUTER}:":
            if stripped and indent == 8:
                section = stripped
            if section == "actions:":
                if stripped and indent == 12:
                    skipping_transition = not stripped.startswith(f"go_to_{TOPIC}:")
                if skipping_transition and stripped and indent >= 12:
                    continue
        kept.append(line)
    document.text = "\n".join(kept).rstrip("\n")


def trim_graph(document: scrub.Document) -> None:
    def dump(value: object) -> str:
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)

    graph = json.loads(document.text)
    if dump(graph) != document.text:
        raise BuildError("agent graph can't be re-serialized byte for byte")
    nodes = graph["agentVersion"]["nodes"]
    nodes = [n for n in nodes if n["developerName"] in (ROUTER, TOPIC)]
    for node in nodes:
        if node["developerName"] == ROUTER:
            node["tools"] = [t for t in node["tools"] if t["target"] == TOPIC]
    if len(nodes) != 2:
        raise BuildError("agent graph doesn't hold both kept nodes")
    graph["agentVersion"]["nodes"] = nodes
    document.text = dump(graph)


# ---------------------------------------------------------------------------
# Replacing template text
# ---------------------------------------------------------------------------

QUOTED_VALUE = re.compile(r'^(\s*"?[\w]+"?:[^"]*")(.*)(")$')


def replace_script_text(
    document: scrub.Document, placeholders: Placeholders
) -> list[scrub.LogEntry]:
    edits: list[tuple[int, int, str]] = []
    entries: list[scrub.LogEntry] = []
    block_indent: int | None = None  # inside a "key: |" block of text
    for span, content in scrub.agent_script_fields(document.text):
        stripped = content.strip()
        indent = len(content) - len(content.lstrip(" "))
        key = scrub.agent_script_key(content)
        if block_indent is not None and indent <= block_indent:
            block_indent = None
        new = content
        quoted = QUOTED_VALUE.match(content)
        if block_indent is not None:
            new = placeholders.line(content)
        elif stripped.startswith("|"):
            prefix = content[: content.index("|") + 1]
            new = f"{prefix} {placeholders.line(stripped[1:].strip())}"
        elif key in SCRIPT_TEXT_KEYS:
            if stripped.endswith(": |"):
                block_indent = indent
            elif quoted and quoted.group(2):
                if "\\" in quoted.group(2):
                    raise BuildError(f"{document.path}: escaped string at {span.field}")
                new = quoted.group(1) + placeholders.line(quoted.group(2)) + quoted.group(3)
        if new != content:
            edits.append((span.start, span.end, new))
            entries.append(scrub.log_entry(document, span.field, TEMPLATE_REASON))
    scrub.replace_spans(document, edits)
    return entries


def replace_xml_text(document: scrub.Document, placeholders: Placeholders) -> list[scrub.LogEntry]:
    edits: list[tuple[int, int, str]] = []
    entries: list[scrub.LogEntry] = []
    for span in scrub.xml_spans(document.text, document.path):
        if span.field.rsplit("/", 1)[-1] not in XML_TEXT_TAGS:
            continue
        old = html.unescape(document.text[span.start : span.end])
        new = placeholders.block(old)
        if new != old:
            edits.append((span.start, span.end, html.escape(new, quote=False)))
            entries.append(scrub.log_entry(document, span.field, TEMPLATE_REASON))
    scrub.replace_spans(document, edits)
    return entries


def replace_system_messages(value: str, placeholders: Placeholders) -> str:
    """``system_messages`` is a JSON document inside a JSON string."""
    messages = json.loads(value)
    if json.dumps(messages, ensure_ascii=False) != value:
        raise BuildError("system_messages can't be re-serialized byte for byte")
    for message in messages:
        message["message"] = placeholders.block(message["message"])
    return json.dumps(messages, ensure_ascii=False)


def replace_json_text(document: scrub.Document, placeholders: Placeholders) -> list[scrub.LogEntry]:
    keys = GRAPH_TEXT_KEYS if document.path.endswith(GRAPH) else {"description"}
    edits: list[tuple[int, int, str]] = []
    entries: list[scrub.LogEntry] = []
    for span in scrub.json_spans(document.text, document.path):
        key = span.field.rsplit(".", 1)[-1]
        old = json.loads(document.text[span.start : span.end])
        if key == "system_messages":
            new = replace_system_messages(old, placeholders)
        elif key in keys:
            new = placeholders.block(old)
        else:
            continue
        if new != old:
            edits.append((span.start, span.end, json.dumps(new, ensure_ascii=False)))
            entries.append(scrub.log_entry(document, span.field, TEMPLATE_REASON))
    scrub.replace_spans(document, edits)
    return entries


# ---------------------------------------------------------------------------
# Checks: anything that reads like prose must be a placeholder or a label
# ---------------------------------------------------------------------------


def unexplained_prose(document: scrub.Document) -> list[str]:
    problems: list[str] = []

    def check(field: str, value: str, is_label: bool) -> None:
        if len(value.split()) < 2 or is_label:
            return
        if not (is_placeholder_block(value) or EXPRESSION.fullmatch(value)):
            problems.append(f"{document.path}: {field}")

    start = document.text.lstrip()[:1]
    if start == "<":
        for span in scrub.xml_spans(document.text, document.path):
            tag = span.field.rsplit("/", 1)[-1]
            value = html.unescape(document.text[span.start : span.end]).strip()
            check(span.field, value, tag in XML_LABEL_TAGS)
    elif start in ("{", "["):
        for span in scrub.json_spans(document.text, document.path):
            key = span.field.rsplit(".", 1)[-1]
            value = json.loads(document.text[span.start : span.end])
            if key == "system_messages":
                for message in json.loads(value):
                    check(span.field, message["message"], False)
            else:
                check(span.field, value, key in JSON_LABEL_KEYS)
    else:
        problems += unexplained_script_lines(document)
    return problems


# Every line shape in the kept blocks. A line that matches none fails the build.
SCRIPT_CODE_LINES = [
    re.compile(pattern)
    for pattern in (
        r"(?:start_agent|subagent) \w+:",
        r'"?\w+"?:(?: ->| \|)?',
        r"\w+: @[\w.]+(?: to @[\w.]+)?",
        r"\w+: (?:mutable|linked) \w+(?: = \w+)?",
        r"\w+: (?:True|False)",
        r'"?\w+"?: [\w\[\]]+(?: = @[\w.]+)?',
        r"(?:with|set) [@\w.]+ = (?:\.\.\.|@[\w.]+)",
        r"available when @[\w.]+ == (?:True|False)",
        r"if @[\w.]+:",
        r"transition to @[\w.]+",
    )
]


def unexplained_script_lines(document: scrub.Document) -> list[str]:
    problems: list[str] = []
    block_indent: int | None = None
    for span, content in scrub.agent_script_fields(document.text):
        stripped = content.strip()
        indent = len(content) - len(content.lstrip(" "))
        key = scrub.agent_script_key(content)
        if block_indent is not None and indent <= block_indent:
            block_indent = None
        quoted = re.fullmatch(r'"?\w+"?:[^"]*"(.*)"', stripped)
        if block_indent is not None:
            explained = is_placeholder_block(stripped)
        elif stripped.startswith("|"):
            explained = is_placeholder_block(stripped[1:].strip())
        elif quoted:
            value = quoted.group(1)
            explained = (
                len(value.split()) < 2 or key in SCRIPT_LABEL_KEYS or is_placeholder_block(value)
            )
        else:
            explained = any(p.fullmatch(stripped) for p in SCRIPT_CODE_LINES)
            if key in SCRIPT_TEXT_KEYS and stripped.endswith(": |"):
                block_indent = indent
        if not explained:
            problems.append(f"{document.path}: line at {span.field}")
    return problems


def check_originals_gone(documents: list[scrub.Document], placeholders: Placeholders) -> None:
    """No replaced line may survive anywhere, for example copied into another field."""
    originals = [line for line in placeholders.by_line if len(line) >= 15]
    for document in documents:
        decoded = html.unescape(document.text)
        for original in originals:
            if original in decoded:
                number = placeholders.by_line[original][0]
                raise BuildError(f"{document.path}: original of placeholder {number} remains")


def check_graph(document: scrub.Document) -> None:
    graph = json.loads(document.text)["agentVersion"]
    names = {n["developerName"] for n in graph["nodes"]}
    if graph["initialNode"] not in names:
        raise BuildError("agent graph: initialNode was trimmed away")
    router = next(n for n in graph["nodes"] if n["developerName"] == ROUTER)
    if [t["target"] for t in router["tools"]] != [TOPIC]:
        raise BuildError("agent graph: router transitions are wrong")


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

RECORD_ID_FIELDS = ("Id", "BotDefinitionId", "BotUserId")


id_checksum = scrub.id_checksum


def synthetic_id(key_prefix: str, number: int) -> str:
    """A made-up 18-character ID: real key prefix, zero-padded body, valid checksum."""
    if not re.fullmatch(r"[A-Za-z0-9]{3}", key_prefix) or not 0 < number < 1000:
        raise ValueError("expected a 3-character key prefix and a number from 1 to 999")
    id15 = f"{key_prefix}{number:012d}"
    return id15 + id_checksum(id15)


def selected_fields(path: Path) -> set[str]:
    """The fields the recorded query (or queries) asked Salesforce for."""
    soql = json.loads(path.read_text(encoding="utf-8"))["soql"]
    found = set()
    for query in [soql] if isinstance(soql, str) else soql:
        match = re.match(r"SELECT (.+?) FROM ", query)
        if match is None:
            raise BuildError(f"{path.name}: can't read the query's field list")
        found.add(tuple(sorted(f.strip() for f in match.group(1).split(","))))
    if len(found) != 1:
        raise BuildError(f"{path.name}: its queries select different fields")
    return set(found.pop())


def read_rows(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data if isinstance(data, list) else data["records"]
    return [{k: v for k, v in row.items() if k != "attributes"} for row in rows]


def flow_targets(planner: scrub.Document) -> list[str]:
    root = scrub.parse_xml(planner.text, planner.path)
    targets: set[str] = set()
    for topic in (c for c in root.children if c.tag == "localTopics"):
        for action in (c for c in topic.children if c.tag == "localActions"):
            kind = action.child("invocationTargetType")
            target = action.child("invocationTarget")
            if kind is not None and target is not None and kind.value(planner.text) == "flow":
                targets.add(target.value(planner.text))
    return sorted(targets)


def build_records(
    recon: Path, targets: list[str]
) -> tuple[dict[str, str], list[scrub.LogEntry], list[str]]:
    """``(file name -> content, log, real record IDs that must not remain)``."""
    directory = recon / "records"

    def full_flow_name(row: dict[str, Any]) -> str:
        prefix = f"{row['NamespacePrefix']}__" if row["NamespacePrefix"] else ""
        return prefix + str(row["ApiName"])

    sources = {
        "BotDefinition": "BotDefinition.json",
        "BotVersion": "BotVersion.json",
        "FlowDefinitionView": "FlowDefinitionView.json",
        "FlowVersionView": "FlowVersionView_targets_by_definition.json",
    }
    loaded = {name: read_rows(directory / file) for name, file in sources.items()}
    tables = {
        "BotDefinition": [r for r in loaded["BotDefinition"] if r["DeveloperName"] == AGENT],
        "BotVersion": loaded["BotVersion"],
        "FlowDefinitionView": sorted(
            (r for r in loaded["FlowDefinitionView"] if full_flow_name(r) in targets),
            key=full_flow_name,
        ),
        "FlowVersionView": sorted(
            (r for r in loaded["FlowVersionView"] if r["FlowDefinitionViewId"] in targets),
            key=lambda r: str(r["FlowDefinitionViewId"]),
        ),
    }
    for name in ("FlowDefinitionView", "FlowVersionView"):
        if len(tables[name]) != len(targets):
            raise BuildError(f"{name}: expected one row per Flow target")
    # A fixture row holds exactly what Salesforce returned for the recorded query.
    for name, rows in tables.items():
        fields = selected_fields(directory / sources[name])
        if not rows or any(set(row) != fields for row in rows):
            raise BuildError(f"{name}: rows don't hold exactly the queried fields")

    synthetic, entries = replace_record_ids(tables)
    files = {
        f"records/{name}.json": json.dumps(rows, indent=2, sort_keys=True, ensure_ascii=False)
        + "\n"
        for name, rows in tables.items()
    }
    return files, entries, sorted(synthetic)


def replace_record_ids(
    tables: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, str], list[scrub.LogEntry]]:
    """Replace every record ID with a synthetic one, the same real ID always by the same one."""
    synthetic: dict[str, str] = {}
    entries: list[scrub.LogEntry] = []
    for name, rows in tables.items():
        for index, row in enumerate(rows):
            for field in RECORD_ID_FIELDS:
                real = row.get(field)
                if real is None:
                    continue
                if real not in synthetic:
                    synthetic[real] = synthetic_id(real[:3], len(synthetic) + 1)
                row[field] = synthetic[real]
                entries.append(
                    scrub.LogEntry(
                        f"records/{name}.json", f"[{index}].{field}", "record ID -> synthetic ID"
                    )
                )
    return synthetic, entries


# ---------------------------------------------------------------------------
# The two fixtures
# ---------------------------------------------------------------------------

REAL_README = f"""# Real-format fixture

**Retrieved from a Developer Edition org, scrubbed; template text replaced with placeholders.**

Built by `scripts/build_fixtures.py` from a read-only retrieve made on 2026-11-29
(metadata `sourceApiVersion` 68.0). Don't edit these files by hand.

- **Trimmed** to one default topic, `{TOPIC}`, with its five actions. Four target
  managed `SvcCopilotTmpl__*` Flows, whose source can't be retrieved. One targets the
  standard action `streamKnowledgeSearch`.
- The `{ROUTER}` block is kept, reduced to its transition to `{TOPIC}`. It is the
  script's `start_agent` and the agent graph's `initialNode`, so the structure stays whole.
- `Bot`, `BotVersion` and the Agent Script `variables` block are not trimmed.
- **Template text** (instructions, descriptions, messages) is replaced with
  `Placeholder text N.` The same original line has the same number in every file,
  including inside the two base64 files. Action references are kept. API names, labels,
  targets and structure are as retrieved.
- **Scrubbed:** the agent username is `agent-user@example.invalid`, and the descriptions
  of the platform-generated `AgentScriptInternal_*` variables are a neutral placeholder.
- **Layout:** metadata type folders as retrieved, plus `records/`. The folder is
  `fx/real/` to keep every tracked path within 160 characters.
- **Records:** only the rows this topic needs, with only the fields Salesforce returned.
  Record IDs are made up: the real key prefix, a zero-padded body and a valid checksum.
  A `FlowVersionView` row belongs to the `FlowDefinitionView` row whose `DurableId`
  equals its `FlowDefinitionViewId` (here, the Flow's full name). That row's
  `ActiveVersionId` equals the version's `DurableId`. The `FlowVersionView` rows come
  from a read-only query on 2026-12-01. The file layout is not the final snapshot
  format, which Milestone 2 defines.
- Record ID suffixes in topic and action names are as retrieved (D-023).

The replacement log is in `docs/SAMPLE_ORG.md`.
"""


def build_real_format(
    recon: Path,
) -> tuple[list[scrub.Document], dict[str, str], list[scrub.LogEntry]]:
    source = recon / "project" / "force-app" / "main" / "default"

    def load(relative: str) -> scrub.Document:
        return scrub.Document.from_bytes(relative, (source / relative).read_bytes())

    documents = {relative: load(relative) for relative in FIXED_FILES}
    topic_folder = full_name(local_topics(documents[PLANNER])[TOPIC], documents[PLANNER].text)
    schema_root = source / PLANNER_DIR / "localActions" / topic_folder
    for path in sorted(schema_root.rglob("*.json")):
        relative = path.relative_to(source).as_posix()
        documents[relative] = load(relative)
    ordered = list(documents.values())

    entries = scrub.scrub_documents(ordered)

    trim_planner(documents[PLANNER])
    trim_agent_script(documents[AUTHORING])
    trim_agent_script(documents[DEFINITION])
    trim_graph(documents[GRAPH])

    placeholders = Placeholders()
    entries += replace_template_text(documents, placeholders)
    records, record_entries, real_ids = build_records(recon, flow_targets(documents[PLANNER]))
    entries += record_entries
    check_real_format(documents, records, placeholders, real_ids)
    return ordered, records, entries


def replace_template_text(
    documents: dict[str, scrub.Document], placeholders: Placeholders
) -> list[scrub.LogEntry]:
    """Replace template text in every file, numbering each original line once."""
    entries: list[scrub.LogEntry] = []
    for relative, document in documents.items():
        known = len(placeholders.by_line)
        if relative.endswith(".agent"):
            entries += replace_script_text(document, placeholders)
        elif relative.endswith(".json"):
            entries += replace_json_text(document, placeholders)
        else:
            entries += replace_xml_text(document, placeholders)
        # These are compiled from the authoring script, so new text in one of
        # them means the same line wasn't matched across files.
        if relative in (DEFINITION, GRAPH) and len(placeholders.by_line) != known:
            raise BuildError(f"{relative}: text that doesn't match the authoring script")
    return entries


def check_real_format(
    documents: dict[str, scrub.Document],
    records: dict[str, str],
    placeholders: Placeholders,
    real_ids: list[str],
) -> None:
    """Fail unless the copies agree, all prose is placeholder text and no identifier remains."""
    ordered = list(documents.values())
    if documents[AUTHORING].text != documents[DEFINITION].text:
        raise BuildError("the decoded definition no longer matches the authoring script")
    check_graph(documents[GRAPH])
    prose = [problem for d in ordered for problem in unexplained_prose(d)]
    if prose:
        raise BuildError("text that is neither placeholder nor label:\n  " + "\n  ".join(prose))
    record_documents = [scrub.Document(name, text) for name, text in records.items()]
    for document in record_documents:
        extra = unexplained_prose(document)
        if extra:
            raise BuildError("unexpected text in records:\n  " + "\n  ".join(extra))
    check_originals_gone(ordered + record_documents, placeholders)
    scrub.verify(ordered + record_documents, real_ids)


def write_fixture(
    root: Path, readme: str, documents: list[scrub.Document], records: dict[str, str]
) -> None:
    """Replace the folder. This script owns everything in it."""
    if root.exists():
        shutil.rmtree(root)
    outputs = {d.path: d.to_bytes() for d in documents}
    outputs.update({name: text.encode("utf-8") for name, text in records.items()})
    outputs["README.md"] = readme.encode("utf-8")
    for name, data in sorted(outputs.items()):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def main(argv: list[str] | None = None) -> int:
    repository = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Build the parser fixtures.")
    parser.add_argument("--recon", type=Path, default=repository / "out" / "m1-recon")
    parser.add_argument("--out", type=Path, default=repository / "fx")
    arguments = parser.parse_args(argv)

    try:
        documents, records, entries = build_real_format(arguments.recon)
    except (BuildError, scrub.ScrubError, OSError, KeyError) as error:
        print(f"fixture build failed, nothing written: {error}", file=sys.stderr)
        return 1

    real = arguments.out / "real"
    try:
        write_fixture(real, REAL_README, documents, records)
    except OSError as error:
        # Never leave a partial fixture that looks complete.
        shutil.rmtree(real, ignore_errors=True)
        print(f"fixture write failed, fixture folders removed: {error}", file=sys.stderr)
        return 1
    print(f"### fx/real\n\n{scrub.format_log(entries)}\n")
    print(f"{len(entries)} replacements. {len(documents) + len(records)} files.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
