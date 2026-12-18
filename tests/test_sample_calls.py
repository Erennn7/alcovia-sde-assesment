import json

import pytest

from helpers import DATA_DIR, assert_exact, ok

SAMPLES = json.loads((DATA_DIR / "sample_calls.json").read_text())


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["tool"] for s in SAMPLES])
def test_sample_call_returns_the_documented_response(client, sample):
    resp = client.post(f"/tools/{sample['tool']}", json=sample["request"])
    expected = sample["response"]
    if sample["tool"] == "search_faqs":
        # The sample note allows other relevant entries after the expected first one.
        data = ok(resp)
        assert list(data) == ["results"]
        assert_exact(data["results"][0], expected["data"]["results"][0])
    else:
        assert resp.status_code == 200
        assert_exact(resp.json(), expected)
