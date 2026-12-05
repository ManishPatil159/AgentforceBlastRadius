"""Extraction from an org: the read-only guard, errors, chunked queries and the records written.

No test runs the real ``sf``: a fake answers from recorded, SYNTHETIC JSON (sf_fake.py).
"""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from sf_fake import FakeSf

from blast_radius.common import ScanError, canonical_json
from blast_radius.extract import records, sf
from blast_radius.extract.records import (
    RECORD_FIELDS,
    check_out_folder,
    extract_records,
)
from blast_radius.extract.sf import ALLOWED_COMMANDS, Completed, ReadOnlyViolation, Sf

ORG = "br-test"
AGENT_USER = "005000000000001AAA"


def _never(arguments: list[str], cwd: Path | None) -> Completed:
    raise AssertionError(f"the guard let `sf {' '.join(arguments)}` through")


def _printing(output: str) -> sf.Transport:
    """A transport whose ``sf`` prints ``output`` and exits 0."""

    def transport(_: list[str], __: Path | None) -> Completed:
        return Completed(0, output, "")

    return transport


class ReadOnlyGuardTests(unittest.TestCase):
    """Anything outside the allow-list raises before a process could start."""

    def test_the_allow_list_holds_only_read_only_commands(self) -> None:
        self.assertEqual(
            set(ALLOWED_COMMANDS),
            {("org", "display"), ("data", "query"), ("project", "retrieve", "start"), ("version",)},
        )

    def test_write_and_unknown_commands_are_refused(self) -> None:
        runner = Sf(ORG, _never)
        for command in (
            ("project", "deploy", "start"),
            ("project", "delete", "source"),
            ("project", "deploy", "validate"),
            ("project", "retrieve", "preview"),
            ("org", "assign", "permset"),
            ("org", "assign", "permsetlicense"),
            ("data", "create", "record"),
            ("data", "update", "record"),
            ("data", "delete", "record"),
            ("data", "upsert", "bulk"),
            ("data", "import", "tree"),
            ("apex", "run"),
            ("agent", "publish", "authoring-bundle"),
            ("org", "delete", "scratch"),
            ("org", "display", "user"),
            ("org",),
            ("data", "query", "extra"),
        ):
            with self.subTest(command=command), self.assertRaises(ReadOnlyViolation):
                runner.run(command)

    def test_flags_outside_the_allow_list_are_refused(self) -> None:
        runner = Sf(ORG, _never)
        for command, flags in (
            (("org", "display"), {"verbose": "true"}),
            (("data", "query"), {"query": "SELECT Id FROM Account"}),
            (("data", "query"), {"use_tooling_api": "true"}),
            (("data", "query"), {"file": "q.soql", "output_file": "x.json"}),
        ):
            # Any: mypy can't tell these keys from run()'s own cwd parameter.
            given: dict[str, Any] = flags
            with self.subTest(flags=flags), self.assertRaises(ReadOnlyViolation):
                runner.run(command, **given)

    def test_shell_metacharacters_and_flag_like_values_are_refused(self) -> None:
        runner = Sf(ORG, _never)
        for value in ("a&b", "a|b", "a>b", "a^b", "%PATH%", 'a"b', "a'b", "a\nb", "--json", "-x"):
            with self.subTest(value=value), self.assertRaises(ReadOnlyViolation):
                runner.run(("data", "query"), file=value)

    def test_the_target_org_is_always_the_one_given(self) -> None:
        with self.assertRaises(ReadOnlyViolation):
            sf.check_read_only(("org", "display"), [("--target-org", "other")], ORG)
        with self.assertRaises(ReadOnlyViolation):
            sf.check_read_only(("org", "display"), [], ORG)
        with self.assertRaises(ReadOnlyViolation):
            sf.check_read_only(
                ("org", "display"), [("--target-org", ORG), ("--target-org", ORG)], ORG
            )

    def test_an_org_name_with_unsafe_characters_is_refused(self) -> None:
        for org in ("", "a b", "a&b", "-x", "a;b"):
            with self.subTest(org=org), self.assertRaises(ScanError):
                Sf(org, _never)

    def test_an_allowed_command_runs_with_json_and_the_target_org(self) -> None:
        fake = FakeSf()
        Sf(ORG, fake).run(("org", "display"))
        self.assertEqual(fake.calls, [["org", "display", "--target-org", ORG, "--json"]])

    def test_paths_and_working_folders_must_be_in_the_temporary_folder(self) -> None:
        runner = Sf(ORG, _never)
        outside = str(Path(__file__).resolve().parent / "q.soql")
        with self.assertRaisesRegex(ReadOnlyViolation, "--file must be inside the temporary"):
            runner.run(("data", "query"), file=outside)
        with self.assertRaisesRegex(ReadOnlyViolation, "--output-dir must be inside"):
            runner.run(("project", "retrieve", "start"), manifest=_temp("p.xml"), output_dir=".")
        with self.assertRaisesRegex(ReadOnlyViolation, "must run inside the temporary folder"):
            runner.run(("org", "display"), cwd=Path(__file__).resolve().parent)

    def test_retrieve_takes_only_a_manifest_and_an_output_folder(self) -> None:
        runner = Sf(ORG, _never)
        for flags in (
            {"metadata": "ApexClass"},
            {"source_dir": _temp("x")},
            {"target_metadata_dir": _temp("x")},
            {"ignore_conflicts": "true"},
            {"package_name": "x"},
        ):
            given: dict[str, Any] = flags
            with self.subTest(flags=flags), self.assertRaises(ReadOnlyViolation):
                runner.run(("project", "retrieve", "start"), **given)

    def test_version_takes_no_org_and_no_flags(self) -> None:
        with self.assertRaises(ReadOnlyViolation):
            sf.check_read_only(("version",), [("--target-org", ORG)], ORG)
        fake = FakeSf()
        self.assertEqual(Sf(ORG, fake).cli_version(), "@salesforce/cli/2.159.7")
        self.assertEqual(fake.calls, [["version", "--json"]])

    def test_a_version_that_isnt_reported_fails(self) -> None:
        for output in ('{"cliVersion": 2}', '{"cliVersion": "a&b"}', "{}"):
            with self.subTest(output=output), self.assertRaisesRegex(ScanError, "no CLI version"):
                Sf(ORG, _printing(output)).cli_version()


def _temp(name: str) -> str:
    return str(Path(tempfile.gettempdir()) / name)


class ErrorTests(unittest.TestCase):
    def test_sf_missing(self) -> None:
        with (
            mock.patch("blast_radius.extract.sf.shutil.which", return_value=None),
            self.assertRaisesRegex(ScanError, r"Salesforce CLI \(sf\) isn't installed"),
        ):
            Sf(ORG).run(("org", "display"))

    def test_the_real_transport_runs_an_argument_list_without_a_shell(self) -> None:
        done = subprocess.CompletedProcess(["sf"], 0, stdout='{"status": 0, "result": {}}')
        with (
            mock.patch("blast_radius.extract.sf.shutil.which", return_value="sf-path"),
            mock.patch("blast_radius.extract.sf.subprocess.run", return_value=done) as run,
        ):
            Sf(ORG).run(("org", "display"))
        arguments, options = run.call_args
        self.assertEqual(arguments[0], ["sf-path", "org", "display", "--target-org", ORG, "--json"])
        self.assertNotIn("shell", options)
        self.assertIs(options["stdin"], subprocess.DEVNULL)
        self.assertEqual(options["env"]["SF_DISABLE_TELEMETRY"], "true")
        self.assertEqual(options["env"]["SF_SKIP_NEW_VERSION_CHECK"], "true")

    def test_a_timeout_fails_loudly(self) -> None:
        with (
            mock.patch("blast_radius.extract.sf.shutil.which", return_value="sf-path"),
            mock.patch(
                "blast_radius.extract.sf.subprocess.run",
                side_effect=subprocess.TimeoutExpired("sf", 1),
            ),
            self.assertRaisesRegex(ScanError, "didn't finish"),
        ):
            Sf(ORG).run(("org", "display"))

    def test_an_org_that_isnt_authenticated(self) -> None:
        fake = FakeSf()
        fake.org_display = {
            "status": 2,
            "exitCode": 2,
            "name": "NamedOrgNotFoundError",
            "message": "Parsing --target-org \n\tNo authorization information found for br-test.",
        }
        with self.assertRaisesRegex(ScanError, r"run `sf org login web --alias br-test`"):
            extract_records(Sf(ORG, fake))

    def test_an_org_that_isnt_connected(self) -> None:
        fake = FakeSf()
        fake.org_display["result"]["connectedStatus"] = "RefreshTokenAuthError"
        with self.assertRaisesRegex(ScanError, r"isn't connected \(RefreshTokenAuthError\)"):
            extract_records(Sf(ORG, fake))

    def test_an_api_version_that_is_too_old(self) -> None:
        fake = FakeSf()
        fake.org_display["result"]["apiVersion"] = "63.0"
        with self.assertRaisesRegex(ScanError, r"API version 63.0; blast-radius needs 64.0"):
            extract_records(Sf(ORG, fake))

    def test_org_display_without_a_valid_org_id_or_version(self) -> None:
        for key, value in (("id", "not-an-id"), ("apiVersion", "sixty")):
            fake = FakeSf()
            fake.org_display["result"][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ScanError, "no valid"):
                extract_records(Sf(ORG, fake))

    def test_a_failed_query_shows_the_command_and_the_query(self) -> None:
        fake = FakeSf()
        fake.failures["BotDefinition"] = {
            "status": 1,
            "name": "INVALID_TYPE",
            "message": "sObject type 'BotDefinition' is not supported.",
        }
        with self.assertRaises(ScanError) as caught:
            extract_records(Sf(ORG, fake))
        message = str(caught.exception)
        self.assertIn("`sf data query --target-org br-test --file ", message)
        self.assertIn("INVALID_TYPE: sObject type 'BotDefinition' is not supported.", message)
        self.assertIn("(query: SELECT Id, DeveloperName", message)

    def test_output_that_isnt_json(self) -> None:
        fake = FakeSf()
        fake.raw_output = "Error: something odd"
        with self.assertRaisesRegex(ScanError, r"didn't return JSON \(exit 1\): boom"):
            extract_records(Sf(ORG, fake))

    def test_json_without_a_result(self) -> None:
        for output, expected in (("[]", "unexpected JSON"), ('{"status": 0}', "no result")):
            runner = Sf(ORG, _printing(output))
            with self.subTest(output=output), self.assertRaisesRegex(ScanError, expected):
                runner.run(("org", "display"))

    def test_query_results_that_arent_records(self) -> None:
        def answer(_: list[str], __: Path | None) -> Completed:
            return Completed(0, '{"status": 0, "result": {"records": "x"}}', "")

        with self.assertRaisesRegex(ScanError, "no list of records"):
            records.query(Sf(ORG, answer), "SELECT Id FROM BotDefinition")

    def test_an_org_without_agents(self) -> None:
        fake = FakeSf()
        fake.tables["BotDefinition"] = []
        with self.assertRaisesRegex(ScanError, "the org has no agents"):
            extract_records(Sf(ORG, fake))

    def test_an_unknown_agent_lists_the_org_agents(self) -> None:
        with self.assertRaisesRegex(
            ScanError,
            "no agent named Nope in the org; its agents are "
            "Helper_Without_User, Lab_Agent, Sample_Service_Agent",
        ):
            extract_records(Sf(ORG, FakeSf()), ["Nope"])

    def test_an_agent_name_that_isnt_an_api_name(self) -> None:
        with self.assertRaisesRegex(ScanError, "expected an agent API name"):
            extract_records(Sf(ORG, FakeSf()), ["Bad Name"])

    def test_an_id_from_the_org_that_isnt_an_id(self) -> None:
        fake = FakeSf()
        fake.tables["BotDefinition"][0]["BotUserId"] = "005' OR Id != '"
        with self.assertRaisesRegex(ScanError, "unexpected record ID"):
            extract_records(Sf(ORG, fake))

    def test_missing_rows_fail_loudly(self) -> None:
        cases: list[tuple[str, str]] = [
            ("User", "an agent user wasn't returned"),
            ("PermissionSet", "assigned permission set"),
            ("MutingPermissionSet", "neither a permission set nor a muting permission set"),
        ]
        for table, expected in cases:
            fake = FakeSf()
            fake.tables[table] = []
            with self.subTest(table=table), self.assertRaisesRegex(ScanError, expected):
                extract_records(Sf(ORG, fake))

    def test_organization_must_be_one_row(self) -> None:
        fake = FakeSf()
        fake.tables["Organization"] = []
        with self.assertRaisesRegex(ScanError, "returned 0 rows, not 1"):
            extract_records(Sf(ORG, fake))

    def test_a_row_without_a_listed_field(self) -> None:
        with self.assertRaisesRegex(ScanError, "User: a row came back without IsActive"):
            records.normalize("User", [{"Id": AGENT_USER, "Username": "u", "ProfileId": None}])


class ChunkTests(unittest.TestCase):
    def test_chunks_give_the_same_records_as_one_query(self) -> None:
        whole = extract_records(Sf(ORG, FakeSf()))
        fake = FakeSf()
        with mock.patch.object(records, "CHUNK", 2):
            chunked = extract_records(Sf(ORG, fake))
        self.assertEqual(chunked.records, whole.records)
        self.assertTrue(any(query.count("'") == 4 for query in fake.queries))

    def test_a_result_cut_short_is_split_until_it_fits(self) -> None:
        agents = ["0Xx000000000001CAA", "0Xx000000000002CAA", "0Xx000000000003CAA"]
        select = records._select("BotVersion")
        whole = records.query_in(Sf(ORG, FakeSf()), select, "BotDefinitionId", agents)
        fake = FakeSf()
        fake.max_rows = 2
        split = records.query_in(Sf(ORG, fake), select, "BotDefinitionId", agents)
        self.assertEqual(len(whole), 4)
        self.assertCountEqual(split, whole)
        # All three cut short (4 rows), then one agent (2 rows) and the other two (2 rows).
        self.assertEqual([query.count("'") // 2 for query in fake.queries], [3, 1, 2])

    def test_one_parent_with_too_many_rows_fails_loudly(self) -> None:
        fake = FakeSf()
        fake.max_rows = 1
        with self.assertRaisesRegex(ScanError, "returned 1 of 2 rows.*org-max-query-limit"):
            records.query_in(
                Sf(ORG, fake),
                records._select("BotVersion"),
                "BotDefinitionId",
                ["0Xx000000000001CAA"],
            )


class ExtractionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fake = FakeSf()
        self.result = extract_records(Sf(ORG, self.fake))

    def test_org_and_agents(self) -> None:
        self.assertEqual(self.result.org.org_id, "00D000000000000AAA")
        self.assertEqual(self.result.org.api_version, "68.0")
        self.assertEqual(
            self.result.agents, ["Helper_Without_User", "Lab_Agent", "Sample_Service_Agent"]
        )

    def test_agent_users_come_from_the_agents_never_from_config(self) -> None:
        self.assertEqual(self.result.agent_users, [AGENT_USER])
        self.assertEqual([row["Id"] for row in self.result.records["User"]], [AGENT_USER])

    def test_only_the_agent_users_permissions_are_read(self) -> None:
        got = self.result.records
        self.assertEqual(
            {row["AssigneeId"] for row in got["PermissionSetAssignment"]}, {AGENT_USER}
        )
        # Assigned, the group's own set, its members and the profile-owned set; each once.
        self.assertCountEqual(
            [row["Name"] for row in got["PermissionSet"]],
            [
                "AgentforceServiceAgentSecureBase",
                "AgentforceServiceAgentUserPsg",
                "Agentforce_Agent_Permissions",
                "Group_Member_One",
                "Group_Member_Two",
                "Support_Agent_Access",
                "X00e000000000001AAA",
            ],
        )
        self.assertEqual(
            {row["ParentId"] for row in got["ObjectPermissions"]},
            {
                "0PS000000000003AAA",
                "0PS000000000004AAA",
                "0PS000000000006AAA",
                "0QM000000000001AAA",
            },
        )
        self.assertEqual(len(got["FieldPermissions"]), 2)
        self.assertEqual([row["Id"] for row in got["PermissionSetGroup"]], ["0PG000000000001AAA"])
        self.assertEqual(len(got["PermissionSetGroupComponent"]), 3)
        self.assertEqual([row["Id"] for row in got["MutingPermissionSet"]], ["0QM000000000001AAA"])

    def test_every_listed_record_file_is_written_with_only_its_fields(self) -> None:
        # The crawl adds FlowDefinitionView and FlowVersionView (test_org_snapshot.py).
        self.assertEqual(
            set(self.result.records), set(RECORD_FIELDS) - {"FlowDefinitionView", "FlowVersionView"}
        )
        for name, rows in self.result.records.items():
            for row in rows:
                self.assertEqual(tuple(row), RECORD_FIELDS[name], name)

    def test_chosen_agents_only(self) -> None:
        fake = FakeSf()
        result = extract_records(Sf(ORG, fake), ["Lab_Agent", "Lab_Agent"])
        self.assertEqual(result.agents, ["Lab_Agent"])
        self.assertEqual(
            [row["BotDefinitionId"] for row in result.records["BotVersion"]],
            ["0Xx000000000002CAA"],
        )

    def test_an_agent_without_a_user_reads_no_permissions(self) -> None:
        result = extract_records(Sf(ORG, FakeSf()), ["Helper_Without_User"])
        self.assertEqual(result.agent_users, [])
        for name in ("User", "PermissionSetAssignment", "PermissionSet", "ObjectPermissions"):
            self.assertEqual(result.records[name], [], name)

    def test_queries_never_touch_business_objects(self) -> None:
        allowed = set(RECORD_FIELDS)
        for query in self.fake.queries:
            self.assertIn(query.split(" FROM ")[1].split()[0], allowed)

    def test_rows_are_sorted_and_the_output_is_byte_identical(self) -> None:
        again = extract_records(Sf(ORG, FakeSf()))
        for name, rows in self.result.records.items():
            data = canonical_json(rows)
            self.assertEqual(data, canonical_json(again.records[name]), name)
            self.assertEqual(rows, sorted(rows, key=canonical_json), name)
            self.assertNotIn(b'"attributes"', data)


class OutFolderTests(unittest.TestCase):
    def test_a_new_or_empty_folder_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            check_out_folder(Path(folder))
            check_out_folder(Path(folder) / "new")

    def test_a_folder_with_files_or_a_file_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "old.txt").write_text("x", encoding="utf-8")
            with self.assertRaisesRegex(ScanError, "isn't an empty folder"):
                check_out_folder(Path(folder))
            with self.assertRaisesRegex(ScanError, "isn't an empty folder"):
                check_out_folder(Path(folder) / "old.txt")
