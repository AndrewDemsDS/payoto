"""Tests run against the mock Jinius unless JINIUS_LIVE=1 is set."""
import os

if os.environ.get("JINIUS_LIVE") != "1":
    os.environ["JINIUS_MODE"] = "mock"

if os.environ.get("BOC_LIVE") != "1":
    os.environ["BOC_MODE"] = "mock"

# Most tests drive debt clearing by hand; tests of automatic clearing switch it back on.
os.environ.setdefault("PAYOTO_AUTO_CLEARING", "off")

# The advisor answers from its rules in tests, never from the language model: a key in a local .env must
# not make tests call it. Set ADVISOR_LIVE=1 to test against the model on purpose.
if os.environ.get("ADVISOR_LIVE") != "1":
    os.environ["OPENROUTER_API_KEY"] = ""

# X-Acting-As (no login) needs PAYOTO_OPEN_DEMO=1; most tests use it. test_fix_110_auth removes it on purpose.
os.environ.setdefault("PAYOTO_OPEN_DEMO", "1")
