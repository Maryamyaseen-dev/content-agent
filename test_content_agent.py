import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app import read_tool_calls
from tool_agent import GroqClient, GroqUnauthorizedError, Reviewer, Writer


class ReviewerTest(unittest.TestCase):
    def setUp(self):
        patcher = patch("tool_agent.log_tool_call")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_fake_claim_is_caught(self):
        sources = [{
            "id": "S1",
            "title": "Khan Academy",
            "url": "https://www.khanacademy.org/",
            "snippet": "Free lessons for learners",
            "evidence": "Khan Academy offers free online lessons and practice exercises.",
        }]
        fake_text = (
            "Khan Academy enrolls 99 million students in virtual classrooms [S1]. "
            "This is useful for learners."
        )

        reviewed, issues = Reviewer(sources).review(fake_text)

        self.assertTrue(issues)
        self.assertNotIn("99 million", reviewed)
        self.assertTrue(any("numeric" in issue["reason"] for issue in issues))

    def test_post_number_is_not_mistaken_for_an_uncited_fact(self):
        source = {
            "id": "S1",
            "title": "Learning",
            "url": "https://example.org/learning",
            "snippet": "",
            "evidence": "Students can practice a skill and build mastery over time.",
        }
        text = "Post 1: Students can practice a skill and build mastery over time [S1]."

        reviewed, issues = Reviewer([source]).review(text)

        self.assertEqual(issues, [])
        self.assertEqual(reviewed, text)


class WriterFormatTest(unittest.TestCase):
    def setUp(self):
        patcher = patch("tool_agent.log_tool_call")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_empty_or_sources_only_draft_is_rejected(self):
        self.assertTrue(Writer.validate_pack(""))
        self.assertTrue(Writer.validate_pack("## Sources\n- S1: source"))

    def test_complete_pack_requires_three_written_posts(self):
        complete_pack = """## BLOG DRAFT
This is a sufficiently substantial blog draft describing evidence based learning strategies and practice.

## THREE SOCIAL POSTS
Post 1: Practice one skill at a time with a clear goal for the week.
Post 2: Review your progress and choose a new learning target today.
Post 3: Build confidence by revisiting skills and learning at your pace.

## NEWSLETTER
Welcome learners. This week, choose a skill to practice, review what you know,
and set a small goal for your next study session.
"""

        self.assertEqual(Writer.validate_pack(complete_pack), [])

    def test_bold_post_labels_with_body_on_next_line_are_valid(self):
        pack = """## BLOG DRAFT
This is a sufficiently substantial blog draft describing evidence based learning strategies and practice.
## THREE SOCIAL POSTS
**Post 1:**
Practice one skill at a time with a clear goal for the week.
**Post 2:**
Review your progress and choose a new learning target today.
**Post 3:**
Build confidence by revisiting skills and learning at your pace.
## NEWSLETTER
Welcome learners. This week, choose a skill to practice, review what you know,
and set a small goal for your next study session.
"""

        self.assertEqual(Writer.validate_pack(pack), [])

    def test_missing_social_post_is_rejected(self):
        incomplete_pack = """## BLOG DRAFT
This is a sufficiently substantial blog draft describing evidence based learning strategies and practice.
## THREE SOCIAL POSTS
Post 1: Practice one skill at a time with a clear goal for the week.
Post 2: Review your progress and choose a new learning target today.
## NEWSLETTER
Welcome learners. This week, choose a skill to practice, review what you know,
and set a small goal for your next study session.
"""

        self.assertIn(
            "Include exactly Post 1, Post 2, and Post 3.",
            Writer.validate_pack(incomplete_pack),
        )


class GroqClientTest(unittest.TestCase):
    @patch.dict("os.environ", {"GROQ_MODEL": "test-model"})
    @patch("tool_agent.requests.post")
    @patch("tool_agent.log_tool_call")
    def test_401_stops_without_retry(self, log_call, post):
        response = Mock(status_code=401)
        post.return_value = response
        client = GroqClient("test-key")

        with self.assertRaises(GroqUnauthorizedError):
            client.chat("system", "user")

        post.assert_called_once()

    @patch.dict("os.environ", {"GROQ_MODEL": "test-model"})
    @patch("tool_agent.requests.post")
    @patch("tool_agent.log_tool_call")
    def test_404_names_unavailable_model(self, log_call, post):
        response = Mock(status_code=404, ok=False)
        post.return_value = response
        client = GroqClient("test-key")

        with self.assertRaisesRegex(RuntimeError, "HTTP 404 for model 'test-model'"):
            client.chat("system", "user")

        post.assert_called_once()


class StreamlitLogTest(unittest.TestCase):
    def test_log_view_hides_credential_fields(self):
        private_value = "do-not-show-this-credential"
        with tempfile.TemporaryDirectory() as folder:
            log_path = Path(folder) / "tool_calls.jsonl"
            log_path.write_text(
                json.dumps({
                    "timestamp": "2026-01-01T00:00:00Z",
                    "tool": "groq.chat",
                    "status": "ok",
                    "details": {
                        "model": "safe-model",
                        "api_key": private_value,
                        "authorization": private_value,
                    },
                }) + "\n",
                encoding="utf-8",
            )
            with patch("app.LOG_FILE", log_path):
                rendered_records = str(read_tool_calls())

        self.assertIn("safe-model", rendered_records)
        self.assertNotIn(private_value, rendered_records)


if __name__ == "__main__":
    unittest.main()
