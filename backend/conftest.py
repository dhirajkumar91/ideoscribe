"""Shared pytest setup."""

import os

# Tests use fake providers; their token counts must not reach the database.
os.environ["AI_USAGE_TRACKING"] = "off"
# Simulated Groq/Gemini failures must not call real backup accounts.
os.environ["GROQ_BACKUP"] = "off"
os.environ["OPENAI_BACKUP"] = "off"
# Test files must never reach the real R2 bucket.
os.environ["STORAGE_MODE"] = "local"
