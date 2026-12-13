"""Check the email settings by sending a test code.

    python scripts/send_test_email.py you@example.com
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from auth.email_sender import EmailSendError, send_code, smtp_configured  # noqa: E402

if len(sys.argv) != 2:
    sys.exit(__doc__)
if not smtp_configured():
    sys.exit("Email is not configured: set SMTP_HOST, SMTP_USER and SMTP_PASSWORD in backend/.env.")
try:
    send_code(sys.argv[1], "123456", "login")
except EmailSendError:
    sys.exit("Sending failed; see the error above. For Gmail, SMTP_PASSWORD must be an App Password.")
print(f"Sent a test email to {sys.argv[1]}.")
