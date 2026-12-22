"""End-to-end automated unit test suite for Session2Skill (zero external dependencies)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from session2skill.cli import main as cli_main
from session2skill.dedup import check_overlap, jaccard_similarity
from session2skill.distiller import distill_session
from session2skill.installer import install_skill_draft, write_claude_hook
from session2skill.mcp_server import handle_rpc_request, serve_stdio
from session2skill.parsers import parse_session_file
from session2skill.redactor import redact_text
from session2skill.scorer import score_session

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"


class TestRedactor(unittest.TestCase):
    def test_redacts_api_keys_db_passwords_emails_and_paths(self) -> None:
        raw = (
            "Use OPENAI_API_KEY=sk-proj-secret1234567890abcdef and ghp_abcdef12345678901234 "
            "with postgresql://root:TopSecret88@db.local:5432/app "
            "contact dev@acme.io at /Users/alice/work or C:\\Users\\Bob\\code"
        )
        clean, count = redact_text(raw)
        self.assertGreaterEqual(count, 6)
        self.assertNotIn("sk-proj-secret1234567890abcdef", clean)
        self.assertNotIn("ghp_abcdef12345678901234", clean)
        self.assertNotIn("TopSecret88", clean)
        self.assertNotIn("dev@acme.io", clean)
        self.assertNotIn("/Users/alice/", clean)
        self.assertNotIn("C:\\Users\\Bob\\", clean)
        self.assertIn("[REDACTED_API_KEY]", clean)
        self.assertIn("[REDACTED_PASSWORD]", clean)


class TestParsersAndScorer(unittest.TestCase):
    def test_struggle_to_fix_scores_high(self) -> None:
        trace = parse_session_file(EXAMPLES_DIR / "claude_code_debugging_session.jsonl")
        self.assertEqual(trace.source_format, "claude_code")
        self.assertGreaterEqual(len(trace.turns), 6)

        sc = score_session(trace)
        self.assertTrue(sc.worth_distilling)
        self.assertTrue(sc.struggle_to_fix)
        self.assertGreaterEqual(sc.total, 80)
        self.assertGreaterEqual(sc.command_count, 2)

    def test_chitchat_noise_rejected(self) -> None:
        trace = parse_session_file(EXAMPLES_DIR / "chitchat_noise_session.jsonl")
        sc = score_session(trace)
        self.assertFalse(sc.worth_distilling)
        self.assertFalse(sc.struggle_to_fix)
        self.assertLess(sc.total, 30)

    def test_markdown_transcript_parser(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            md = Path(tmp) / "chat.md"
            md.write_text(
                "## User\nFix npm EPERM error on Windows.\n\n"
                "## Assistant\nError: EPERM mkdir failed.\n"
                "- Clear cache with `npm cache clean --force`.\n"
                "- Re-run `npm test` and verified all tests passed.\n",
                encoding="utf-8",
            )
            trace = parse_session_file(md)
            self.assertEqual(trace.source_format, "markdown")
            self.assertEqual(len(trace.turns), 2)
            sc = score_session(trace)
            self.assertTrue(sc.struggle_to_fix)


class TestDistillerDedupAndInstaller(unittest.TestCase):
    def test_distill_redacts_secrets_from_example_session(self) -> None:
        trace = parse_session_file(EXAMPLES_DIR / "claude_code_debugging_session.jsonl")
        draft, sc = distill_session(trace, use_llm=False)
        self.assertTrue(sc.worth_distilling)
        self.assertGreaterEqual(draft.redacted_count, 2)
        self.assertNotIn("SuperSecret99", draft.markdown)
        self.assertNotIn("ops@company.com", draft.markdown)
        self.assertIn("## Verified Procedure", draft.markdown)
        self.assertIn("## Pitfalls & Dead-Ends to Avoid", draft.markdown)
        self.assertIn("## Verification", draft.markdown)

    def test_create_skip_merge_and_cursor_mdc_install(self) -> None:
        trace = parse_session_file(EXAMPLES_DIR / "claude_code_debugging_session.jsonl")
        draft, _ = distill_session(trace, use_llm=False, custom_slug="fix-docker-postgres-ci")

        with tempfile.TemporaryDirectory() as tmp:
            # 1. CREATE in Claude Code target
            d1, path1 = install_skill_draft(draft, project_dir=tmp, target="claude")
            self.assertEqual(d1.action, "CREATE")
            self.assertIsNotNone(path1)
            assert path1 is not None
            self.assertTrue(path1.exists())
            self.assertTrue(str(path1).endswith("SKILL.md"))

            # 2. Re-installing identical skill triggers SKIP (anti-Skill-Rot)
            d2, _ = install_skill_draft(draft, project_dir=tmp, target="claude")
            self.assertEqual(d2.action, "SKIP")
            self.assertGreaterEqual(d2.similarity, 0.78)

            # 3. Partially overlapping draft with novel pitfall triggers MERGE
            modified = draft.markdown + "\n- Also set POSTGRES_HOST_AUTH_METHOD=trust in ephemeral CI containers.\n"
            dec = check_overlap(modified, Path(tmp) / ".claude" / "skills", skip_threshold=0.95, merge_threshold=0.35, source_tag="sess-2")
            self.assertEqual(dec.action, "MERGE")
            self.assertIn("POSTGRES_HOST_AUTH_METHOD=trust", dec.merged_markdown)

            # 4. Cursor target writes `.mdc` with alwaysApply: false
            d_cur, path_cur = install_skill_draft(draft, project_dir=tmp, target="cursor")
            self.assertEqual(d_cur.action, "CREATE")
            assert path_cur is not None
            self.assertEqual(path_cur.suffix, ".mdc")
            self.assertIn("alwaysApply: false", path_cur.read_text(encoding="utf-8"))

            # 5. Claude Code Stop hook installs idempotently
            h1 = write_claude_hook(tmp)
            h2 = write_claude_hook(tmp)
            self.assertEqual(h1, h2)
            cfg = json.loads(h1.read_text(encoding="utf-8"))
            self.assertEqual(len(cfg["hooks"]["Stop"]), 1)

    def test_jaccard_similarity_bounds(self) -> None:
        self.assertEqual(jaccard_similarity("docker postgres pytest", "docker postgres pytest"), 1.0)
        self.assertEqual(jaccard_similarity("docker postgres", "kubernetes helm"), 0.0)


class TestMcpServerAndCli(unittest.TestCase):
    def test_mcp_initialize_list_and_call(self) -> None:
        init_resp = handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert init_resp is not None
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "session2skill")

        list_resp = handle_rpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert list_resp is not None
        tool_names = [t["name"] for t in list_resp["result"]["tools"]]
        self.assertEqual(tool_names, ["scan_sessions", "distill_session", "check_skill_overlap", "install_skill"])

        scan_resp = handle_rpc_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "scan_sessions", "arguments": {"path": str(EXAMPLES_DIR)}},
            }
        )
        assert scan_resp is not None
        self.assertFalse(scan_resp["result"]["isError"])
        data = json.loads(scan_resp["result"]["content"][0]["text"])
        self.assertGreaterEqual(data["scanned"], 2)
        self.assertTrue(data["sessions"][0]["worth_distilling"])

    def test_stdio_loop_handles_multiple_requests(self) -> None:
        req_lines = "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            ]
        ) + "\n"
        out = io.StringIO()
        code = serve_stdio(io.StringIO(req_lines), out)
        self.assertEqual(code, 0)
        responses = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(responses), 2)

    def test_cli_scan_and_install_smoke(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc1 = cli_main(["scan", str(EXAMPLES_DIR), "--json"])
            self.assertEqual(rc1, 0)
            rc2 = cli_main(
                [
                    "install",
                    str(EXAMPLES_DIR / "claude_code_debugging_session.jsonl"),
                    "--target",
                    "claude",
                    "--project-dir",
                    tmp,
                ]
            )
            self.assertEqual(rc2, 0)


if __name__ == "__main__":
    unittest.main()
