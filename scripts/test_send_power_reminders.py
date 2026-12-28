from contextlib import redirect_stdout
from io import StringIO
import unittest

from send_power_reminders import main


class RetiredTelegramReminderTests(unittest.TestCase):
    def test_legacy_telegram_sender_remains_disabled(self):
        output = StringIO()
        with redirect_stdout(output):
            result = main()

        self.assertEqual(result, 0)
        self.assertEqual(
            output.getvalue().strip(),
            "Telegram power-schedule reminders are disabled.",
        )


if __name__ == "__main__":
    unittest.main()
