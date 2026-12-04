"""Quick tests for scripts\\mailer.py with smtplib mocked (no database, no real mail server).

Run:  .venv\\Scripts\\python.exe -m unittest discover -s scripts\\tests -v
"""

import os
import smtplib
import sys
import tempfile
import unittest
from email import message_from_bytes
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import mailer  # noqa: E402

LOGIN = {"SMTP_USER": "pipeline@example.com", "SMTP_PASSWORD": "not-a-real-password"}


class SendMailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.attachment = tmp / "report.xlsx"
        self.attachment.write_bytes(b"PK fake xlsx")
        patches = [
            mock.patch.object(mailer, "MAIL_DIR", tmp / "mail"),
            mock.patch.object(mailer, "_load_env", lambda: None),     # never read the real .env
            mock.patch.dict(os.environ, {}, clear=False),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        for key in ("SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM"):
            os.environ.pop(key, None)
        self.addCleanup(self.tmp.cleanup)

    def send(self, to=("A@Example.com", "b@example.com")):
        return mailer.send_mail(None, "Pipeline check OK - all 5 files match the database",
                                "<p>hi</p>", "hi", [self.attachment], list(to))

    def test_no_recipients_is_skipped(self):
        res = self.send(to=[])
        self.assertEqual(res["status"], "skipped")
        self.assertIsNone(res["eml_path"])

    def test_not_configured_is_saved_as_eml(self):
        res = self.send()
        self.assertEqual(res["status"], "saved")
        msg = message_from_bytes(Path(res["eml_path"]).read_bytes())
        self.assertEqual(msg["To"], "a@example.com, b@example.com")
        names = [p.get_filename() for p in msg.walk() if p.get_filename()]
        self.assertEqual(names, ["report.xlsx"])

    def test_sent_with_starttls(self):
        os.environ.update(LOGIN)
        with mock.patch("smtplib.SMTP") as smtp:
            server = smtp.return_value
            res = self.send()
        self.assertEqual(res["status"], "sent", res["detail"])
        self.assertIn("Mail sent to 2 recipients", res["detail"])
        smtp.assert_called_once_with("smtp.gmail.com", 587, timeout=30)
        server.starttls.assert_called_once()
        server.login.assert_called_once_with(LOGIN["SMTP_USER"], LOGIN["SMTP_PASSWORD"])
        server.send_message.assert_called_once()
        self.assertTrue(Path(res["eml_path"]).is_file())
        self.assertNotIn(LOGIN["SMTP_PASSWORD"], res["detail"])

    def test_auth_error_is_failed_with_hint(self):
        os.environ.update(LOGIN)
        with mock.patch("smtplib.SMTP") as smtp:
            server = smtp.return_value
            server.login.side_effect = smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
            res = self.send()
        self.assertEqual(res["status"], "failed")
        self.assertIn("authentication failed", res["detail"])
        self.assertIn("App Password", res["detail"])
        self.assertNotIn(LOGIN["SMTP_PASSWORD"], res["detail"])
        self.assertTrue(Path(res["eml_path"]).is_file())

    def test_unreachable_server_is_failed(self):
        os.environ.update(LOGIN)
        with mock.patch("smtplib.SMTP", side_effect=ConnectionRefusedError(10061, "refused")):
            res = self.send()
        self.assertEqual(res["status"], "failed")
        self.assertIn("could not reach smtp.gmail.com:587", res["detail"])

    def test_mail_status_has_no_secret(self):
        os.environ.update(LOGIN)
        st = mailer.mail_status()
        self.assertEqual(st, {"provider": "gmail", "host": "smtp.gmail.com", "port": 587,
                              "configured": True, "sender": "pipeline@example.com"})


if __name__ == "__main__":
    unittest.main()
