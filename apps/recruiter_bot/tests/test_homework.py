import unittest

from recruiter_bot.homework import extract_fenced_files


class HomeworkExtractionTest(unittest.TestCase):
    def test_extracts_fenced_files_with_crlf_email_line_endings(self) -> None:
        body = "```go.mod\r\nmodule candidate/orderbook\r\n```\r\n\r\n```main.go\r\npackage main\r\n```\r\n"

        files = extract_fenced_files(body)

        self.assertIn("go.mod", files)
        self.assertIn("main.go", files)


if __name__ == "__main__":
    unittest.main()
