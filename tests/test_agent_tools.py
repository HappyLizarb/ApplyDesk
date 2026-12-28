"""The agent's MCP tools run against a real synthetic workspace without provider or browser access."""

import uuid

from workspace_fixture import WorkspaceFixture
from applydesk.tool_catalog import AGENT_DEFINITIONS, RUN_TOOLS
from applydesk.workspace import PROFILE_CHANGED


class AgentToolTests(WorkspaceFixture):
    def setUp(self):
        """Call tools through the engine exactly as the HTTP endpoint does, with one helper session."""
        super().setUp()
        self.agent = self.w.agent
        self.session = uuid.uuid4().hex
        self.fact = {"text": "Built a Python data pipeline in a course project.", "kind": "projects",
                     "basis": "User said so in this conversation"}

    def call(self, name, data=None, session=None):
        """Run one tool call for the current (or a given) helper session."""
        return self.agent.call(session or self.session, name, {} if data is None else data)

    def record(self, facts=(), retract_ids=()):
        """Record facts and retractions in one call."""
        return self.call("record_facts", {"facts": list(facts), "retract_ids": list(retract_ids)})

    def test_unknown_tools_and_malformed_arguments_fail_closed(self):
        for name in ("run_applications", "find_jobs", "apply_to_job", "approve_agreement", "../workspace_overview"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "unavailable"):
                self.call(name)
        for data in ({"extra": 1}, None, []):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.agent.call(self.session, "workspace_overview", data)

    def test_every_run_tool_in_the_catalogue_has_its_handler(self):
        """A run tool without one would be answered as a document read."""
        self.assertEqual(set(self.agent.tools.run_tools), set(RUN_TOOLS))
        self.assertEqual(list(AGENT_DEFINITIONS)[list(AGENT_DEFINITIONS).index("record_job_outcome") + 1], "write_cover_letter")
        self.assertEqual(AGENT_DEFINITIONS["write_cover_letter"][1], {"run_id": {"type": "string"}, "job_id": {"type": "string"},
                                                                      "text": {"type": "string"}})

    def test_all_tools_reject_extra_or_missing_fields_before_dispatch(self):
        """Check the catalog boundary before a handler can read a secret or change the workspace."""
        for name, (_, properties) in AGENT_DEFINITIONS.items():
            args = dict.fromkeys(properties, "")
            with self.subTest(tool=name, case="extra"), self.assertRaisesRegex(ValueError, "Expected fields"):
                self.call(name, {**args, "unexpected": True})
            for key in properties:
                with self.subTest(tool=name, missing=key), self.assertRaisesRegex(ValueError, "Expected fields"):
                    self.call(name, {k: v for k, v in args.items() if k != key})

    def test_sessions_must_come_from_the_helper_and_closing_stops_calls(self):
        for session in ("", "not-hex", "A" * 32, None):
            with self.subTest(session=session), self.assertRaises(PermissionError):
                self.agent.call(session, "workspace_overview", {})
        self.agent.close()
        with self.assertRaises(InterruptedError):
            self.call("workspace_overview")

    def test_overview_lists_jobs_documents_and_runs_without_drafts(self):
        result = self.call("workspace_overview")
        self.assertEqual(set(result), {"jobs", "documents", "application_runs", "open_run"})
        self.assertIsNone(result["open_run"])
        self.assertEqual([job["id"] for job in result["jobs"]], [self.job["id"]])
        self.assertEqual(result["documents"][0]["category"], "General")
        self.assertEqual(result["application_runs"], [])

    def test_read_profile_omits_sensitive_disclosures(self):
        profile = self.call("read_profile")
        self.assertEqual(profile["identity"]["legal_name"], "Alex Test")
        self.assertNotIn("disability", profile["preferences"])
        self.assertNotIn("relative_companies", profile["preferences"])

    def test_record_facts_saves_agent_sourced_facts_once(self):
        revision = self.w.profile()["revision"]
        self.w.store.job(self.job["id"], status="manual_review")  # A form filled before this fact existed.
        result = self.record([self.fact, dict(self.fact)])
        self.assertEqual(self.w.store.get("job", self.job["id"])["exceptions"], [PROFILE_CHANGED])
        saved = self.w.profile()["chat_evidence"]
        self.assertEqual(len(result["facts"]), 1)
        self.assertEqual(saved[0]["sources"], [{"role": "agent", "origin": "mcp", "basis": self.fact["basis"]}])
        self.assertEqual(self.w.profile()["revision"], revision + 1)
        self.assertIn(saved[0]["id"], {fact["id"] for fact in self.call("read_profile")["facts"]})
        self.record([self.fact])
        self.assertEqual(self.w.profile()["revision"], revision + 1)

    def test_record_facts_rejects_agreements_bad_kinds_veteran_answers_and_bad_shapes(self):
        cases = [[{**self.fact, "kind": "application_agreement"}], [{**self.fact, "kind": "veteran_service"}],
                 [{"text": "Python", "kind": "skill"}], [{**self.fact, "text": "  "}], [self.fact] * 21]
        for facts in cases:
            with self.subTest(facts=facts[0]), self.assertRaises(ValueError):
                self.record(facts)
        self.assertEqual(self.w.profile()["chat_evidence"], [])

    def test_veteran_service_answer_updates_the_profile_preference(self):
        result = self.record([{**self.fact, "kind": "veteran_service", "text": "no"}])
        self.assertTrue(result["veteran_service_saved"])
        self.assertEqual(self.w.profile()["preferences"]["veteran_service"], "no")

    def test_retractions_remove_only_existing_facts(self):
        identity = self.record([self.fact])["facts"][0]["id"]
        for facts, retract in (([], ["chat.unknown"]), ([self.fact], [identity]), ([], [7])):
            with self.subTest(retract=retract), self.assertRaises(ValueError):
                self.record(facts, retract)
        self.assertEqual(self.record([], [identity, identity])["retracted_ids"], [identity])
        self.assertEqual(self.w.profile()["chat_evidence"], [])
