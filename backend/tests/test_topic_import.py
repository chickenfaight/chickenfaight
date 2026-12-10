import tempfile
import unittest
from pathlib import Path

from app.db.seed import read_topics


class TopicFileTests(unittest.TestCase):
    def read(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "topics.txt"
            path.write_text(text, encoding="utf-8")
            return read_topics(path)

    def test_comments_whitespace_and_unicode(self):
        self.assertEqual(
            self.read("  # comment\n\n Culture | Café culture | Support cafés | Oppose cafés \n"),
            [("Culture", "Debate", "Café culture", "Support cafés", "Oppose cafés")],
        )

    def test_multi_game_formats(self):
        self.assertEqual(
            self.read(
                "Nature | Poem | Summer storm\n"
                "Sci-Fi | short story | First contact | | \n"
                "Food | debate | Pizza? | Yes | No\n"
            ),
            [
                ("Nature", "Poem", "Summer storm", "", ""),
                ("Sci-Fi", "Short Story", "First contact", "", ""),
                ("Food", "Debate", "Pizza?", "Yes", "No"),
            ],
        )

    def test_invalid_fields_report_line_number(self):
        for line in [
            "topic|pro|con",
            "category|topic|pro|con|extra",
            "category|Debate|OnlyThreeFields",
            "category|UnknownGame|Topic",
            "|topic|pro|con",
            "category|topic||con",
            "x" * 256 + "|topic|pro|con",
        ]:
            with self.subTest(line=line):
                with self.assertRaisesRegex(ValueError, r"topics.txt:2:"):
                    self.read("category|valid|pro|con\n" + line)

    def test_maximum_length_is_accepted(self):
        fields = ("c" * 255, "x" * 255, "y" * 255, "z" * 255)
        self.assertEqual(self.read("|".join(fields)), [(fields[0], "Debate", fields[1], fields[2], fields[3])])

    def test_example_file(self):
        path = Path(__file__).resolve().parents[1] / "topics.example.txt"
        topics = read_topics(path)
        # Parses without errors and has no duplicates; the count changes as topics are added.
        self.assertGreater(len(topics), 50)
        self.assertEqual(len(set(topics)), len(topics))
