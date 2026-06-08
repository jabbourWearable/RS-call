"""LIVE Twilio verification — places a REAL outbound call.

This is opt-in and intentionally excluded from CI and default runs:
  * marked `live`
  * skipped unless TWILIO_TEST_TO_NUMBER is set in the environment

It uses the real Twilio credentials from your .env and the existing
TwilioClient.create_test_call(...). A successful API call returns a call SID,
which confirms the Twilio integration (credentials + REST API) works end to end.
The destination phone will ring; when answered Twilio fetches TwiML from
settings.BASE_URL (audio only connects if that URL is publicly reachable).

Run it:
    TWILIO_TEST_TO_NUMBER=+9725XXXXXXXX venv/bin/python -m pytest \
        tests/test_twilio_live.py -m live -s
"""
import os

import pytest

from app.integrations.twilio_client import TwilioClient

_TO = os.environ.get("TWILIO_TEST_TO_NUMBER")


@pytest.mark.live
@pytest.mark.skipif(not _TO, reason="set TWILIO_TEST_TO_NUMBER to place a real verification call")
def test_twilio_places_real_call():
    client = TwilioClient()
    call = client.create_test_call(_TO)

    assert call is not None
    assert getattr(call, "sid", None), "Twilio did not return a call SID"
    # Visible confirmation when run with -s.
    print(f"\n✅ Twilio call created: sid={call.sid} to={_TO} status={getattr(call, 'status', '?')}")
