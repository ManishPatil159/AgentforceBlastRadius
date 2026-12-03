"""Tests for the sample scrub. All values are synthetic.

Standard library only, so they run before the dev tools arrive in Milestone 2:
    python -m unittest discover -s tests
"""

from __future__ import annotations

import base64
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import scrub_sample

from blast_radius import scrub

# Built from parts so that no file in the repo contains something shaped like
# a real org ID or agent username.
ORG_ID = "00D" + "xx0000001AbCd"
USERNAME = "demo_agent@" + ORG_ID.lower() + "1234567890.ext"

SCRIPT = f'config:\n    developer_name: "Demo"\naccess:\n    default_agent_user: "{USERNAME}"\n'
BOT = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    f"<Bot>\n    <botUser>{USERNAME}</botUser>\n    <label>Demo</label>\n</Bot>\n"
)
BOT_VERSION = """<BotVersion>
    <conversationVariables>
        <description>Some platform wording</description>
        <developerName>AgentScriptInternal_next_topic</developerName>
    </conversationVariables>
    <conversationVariables>
        <description>Our own wording</description>
        <developerName>isVerified</developerName>
    </conversationVariables>
</BotVersion>
"""


def encoded(path: str, text: str) -> scrub.Document:
    return scrub.Document.from_bytes(path, base64.b64encode(text.encode()))


def sample() -> list[scrub.Document]:
    return [
        scrub.Document("bots/Demo/Demo.bot-meta.xml", BOT),
        scrub.Document("bots/Demo/v1.botVersion-meta.xml", BOT_VERSION),
        scrub.Document("aiAuthoringBundles/Demo_1/Demo_1.agent", SCRIPT),
        encoded("genAiPlannerBundles/Demo_v1/agentScript/Demo_v1_definition.agent", SCRIPT),
    ]


class DocumentTests(unittest.TestCase):
    def test_base64_round_trips_in_each_layout(self) -> None:
        body = base64.b64encode(("text " * 60).encode())
        wrapped = b"\r\n".join(body[i : i + 76] for i in range(0, len(body), 76)) + b"\r\n"
        for data in (body, body + b"\n", wrapped):
            document = scrub.Document.from_bytes("a.agent", data)
            self.assertTrue(document.encoded)
            self.assertEqual(document.to_bytes(), data)

    def test_plain_text_is_not_treated_as_base64(self) -> None:
        self.assertFalse(scrub.Document.from_bytes("a.agent", SCRIPT.encode()).encoded)

    def test_unreadable_content_fails(self) -> None:
        for data in (b"\xff\xfe\x00", base64.b64encode(b"\xff" * 30)):
            with self.assertRaises(scrub.ScrubError):
                scrub.Document.from_bytes("a.bin", data)


class ScrubTests(unittest.TestCase):
    def test_replaces_every_copy_including_base64(self) -> None:
        documents = sample()
        entries = scrub.scrub_documents(documents)
        scrub.verify(documents)
        for document in documents:
            self.assertNotIn(USERNAME, document.text)
        decoded = base64.b64decode(documents[3].to_bytes()).decode()
        self.assertIn(scrub.PLACEHOLDER_USERNAME, decoded)
        self.assertEqual(
            sorted(e.field for e in entries),
            [
                "(base64) access.default_agent_user",
                "access.default_agent_user",
                "botUser",
                "conversationVariables[AgentScriptInternal_next_topic]/description",
            ],
        )

    def test_is_deterministic_and_idempotent(self) -> None:
        first, second = sample(), sample()
        self.assertEqual(scrub.scrub_documents(first), scrub.scrub_documents(second))
        after = [d.to_bytes() for d in first]
        self.assertEqual(after, [d.to_bytes() for d in second])
        self.assertEqual(scrub.scrub_documents(first), [])
        self.assertEqual(after, [d.to_bytes() for d in first])

    def test_only_platform_variable_descriptions_change(self) -> None:
        documents = sample()
        scrub.scrub_documents(documents)
        self.assertNotIn("Some platform wording", documents[1].text)
        self.assertIn("Our own wording", documents[1].text)

    def test_log_never_contains_the_old_value(self) -> None:
        log = scrub.format_log(scrub.scrub_documents(sample()))
        self.assertNotIn(USERNAME, log)
        self.assertNotIn("Some platform wording", log)

    def test_two_different_agent_users_fail(self) -> None:
        other = BOT.replace(USERNAME, "other@example.invalid")
        documents = [*sample(), scrub.Document("bots/Other/Other.bot-meta.xml", other)]
        with self.assertRaises(scrub.ScrubError):
            scrub.scrub_documents(documents)


class VerifyTests(unittest.TestCase):
    def assert_fails(self, document: scrub.Document, forbidden: tuple[str, ...] = ()) -> str:
        with self.assertRaises(scrub.ScrubError) as caught:
            scrub.verify([document], forbidden)
        return str(caught.exception)

    def test_org_id_alone_fails_and_is_masked(self) -> None:
        message = self.assert_fails(scrub.Document("a.json", f'{{"id": "{ORG_ID}"}}'))
        self.assertIn("org ID", message)
        self.assertNotIn(ORG_ID, message)

    def test_identifier_hidden_by_an_encoding_fails(self) -> None:
        nested = base64.b64encode(f"user: {USERNAME}".encode()).decode()
        hidden = {
            "base64 file": encoded("a.agent", SCRIPT),
            "base64 inside a file": scrub.Document("a.json", f'{{"blob": "{nested}"}}'),
            "base64 inside base64": encoded("a.json", f'{{"blob": "{nested}"}}'),
            "XML entity": scrub.Document("a.xml", USERNAME.replace("@", "&#64;")),
            "JSON escape": scrub.Document("a.json", USERNAME.replace("@", "\\u0040")),
            "URL encoding": scrub.Document("a.txt", USERNAME.replace("@", "%40")),
            "file name": scrub.Document(f"{ORG_ID}.txt", "nothing"),
        }
        for label, document in hidden.items():
            with self.subTest(label):
                self.assert_fails(document)

    def test_forbidden_value_fails(self) -> None:
        self.assert_fails(scrub.Document("a.txt", "id 005ABC"), ("005abc",))

    def test_placeholders_and_agent_script_references_pass(self) -> None:
        text = (
            f"{scrub.PLACEHOLDER_USERNAME} someone@example.com 00D000000000000AAA\n"
            "go: @utils.transition to @subagent.CaseManagement\n"
        )
        scrub.verify([scrub.Document("a.agent", text)])


class ExclusionTests(unittest.TestCase):
    PLANNER = "genAiPlannerBundles/Demo_v1"
    SCHEMA = PLANNER + "/localActions/Topic_1/Action_1/input/schema.json"

    def test_only_action_schema_files_are_excluded(self) -> None:
        for path in (
            self.SCHEMA,
            "force-app/main/default/" + self.SCHEMA.replace("/input/", "/output/"),
        ):
            self.assertTrue(scrub.is_excluded_from_sample(path), path)
        for path in (
            self.PLANNER + "/Demo_v1.genAiPlannerBundle",
            self.PLANNER + "/agentGraph/Demo_v1_graph.json",
            self.PLANNER + "/localActions/Topic_1/Action_1/other/schema.json",
            self.PLANNER + "/localActions/Topic_1/Action_1/input/other.json",
            "lwc/demo/input/schema.json",
        ):
            self.assertFalse(scrub.is_excluded_from_sample(path), path)

    def run_command(self, *arguments: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            status = scrub_sample.main(list(arguments))
        return status, output.getvalue()

    def test_command_removes_excluded_files_and_prints_them(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            keep = root / self.PLANNER / "Demo_v1.genAiPlannerBundle"
            drop = root / self.SCHEMA
            for path, content in ((keep, "<Bundle><a>b</a></Bundle>\n"), (drop, "{}\n")):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")

            status, output = self.run_command(folder, "--check")
            self.assertEqual(status, 1)
            self.assertTrue(drop.exists())

            status, output = self.run_command(folder)
            self.assertEqual(status, 0, output)
            self.assertIn(scrub.EXCLUSION_PATTERN, output)
            self.assertIn("Files excluded: 1", output)
            self.assertIn(self.SCHEMA, output)
            self.assertFalse((root / self.PLANNER / "localActions").exists())
            self.assertTrue(keep.exists())

            status, output = self.run_command(folder, "--check")
            self.assertEqual(status, 0, output)
            self.assertIn("Files excluded: 0", output)

    def test_nothing_is_removed_when_the_scrub_fails(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            drop = Path(folder) / self.SCHEMA
            drop.parent.mkdir(parents=True)
            drop.write_text("{}\n", encoding="utf-8")
            (Path(folder) / "note.txt").write_text(ORG_ID + "\n", encoding="utf-8")
            status, _ = self.run_command(folder)
            self.assertEqual(status, 1)
            self.assertTrue(drop.exists())


class SpanTests(unittest.TestCase):
    def test_json_values_are_named_by_their_path(self) -> None:
        text = '{"a": {"b": ["x", {"c": "y"}], "d": 1, "e": "z"}}'
        self.assertEqual(
            [s.field for s in scrub.json_spans(text, "a.json")], ["a.b[0]", "a.b[1].c", "a.e"]
        )

    def test_agent_script_field_names_never_contain_free_text(self) -> None:
        # Field names go into the committed replacement log.
        text = (
            "system:\n"
            "    messages:\n"
            "        welcome: |\n"
            "            Secretword: hello there\n"
            "subagent Topic:\n"
            "    reasoning:\n"
            "        instructions: ->\n"
            "            | Secretword first line\n"
            "              Secretword: continued line\n"
            "                Secretword deeper\n"
            "        actions:\n"
            "            go: @utils.escalate\n"
            "                Secretword stray line\n"
        )
        names = [span.field for span, _ in scrub.agent_script_fields(text)]
        self.assertNotIn("Secretword", " ".join(names))
        self.assertIn("system.messages.welcome.text", names)
        self.assertIn("subagent Topic.reasoning.actions.go", names)

    def test_username_in_free_text_is_logged_without_the_text(self) -> None:
        text = f"system:\n    welcome: |\n        Secretword {USERNAME} says hello\n"
        documents = [*sample(), scrub.Document("x/Other.agent", text)]
        self.assertNotIn("Secretword", scrub.format_log(scrub.scrub_documents(documents)))

    def test_unbalanced_xml_and_doctype_fail(self) -> None:
        for text in ("<a><b></a>", "<!DOCTYPE a><a/>"):
            with self.assertRaises(scrub.ScrubError):
                scrub.parse_xml(text, "a.xml")


if __name__ == "__main__":
    unittest.main()
