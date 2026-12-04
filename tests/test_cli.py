import json
from pathlib import Path

import httpx
import pytest

from traderacli import api
from traderacli.cli import format_item, main, price


@pytest.fixture(autouse=True)
def creds(request, monkeypatch):
    if request.node.get_closest_marker("live"):
        return  # live tests use the real credentials
    monkeypatch.setenv("TRADERA_APP_ID", "1234")
    monkeypatch.setenv("TRADERA_APP_KEY", "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")


def item_json(i, desc="ThinkPad T14s", buy_now=0, next_bid=1500, bids=3):
    return {
        "id": i, "shortDescription": desc, "buyItNowPrice": buy_now, "sellerId": 9,
        "maxBid": 1400, "endDate": "2026-10-01T20:00:00", "nextBid": next_bid,
        "hasBids": True, "isEnded": False, "itemType": "Auction",
        "itemUrl": f"https://www.tradera.com/item/1/{i}/x", "categoryId": 1, "bidCount": bids,
    }


def mock_client(pages, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request)
        page = json.loads(request.content)["pageNumber"]
        return httpx.Response(200, json={
            "totalNumberOfItems": sum(map(len, pages)), "totalNumberOfPages": len(pages),
            "items": pages[page - 1], "errors": [],
        })

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_request_drops_unset_fields():
    body = api.build_request({"searchWords": "a&b", "priceMaximum": 7, "countyId": None})
    assert body == {"searchWords": "a&b", "priceMaximum": 7}


def test_request_rejects_unknown_field():
    with pytest.raises(ValueError):
        api.build_request({"Bogus": 1})


def test_search_paginates_and_sends_auth():
    seen = []
    pages = [[item_json(1)], [item_json(2)]]
    items = list(api.search({"searchWords": "t14s"}, max_pages=5, client=mock_client(pages, seen)))
    assert [it["id"] for it in items] == [1, 2]
    assert str(seen[0].url) == "https://api.tradera.com/v4/search/advanced"
    assert seen[0].method == "POST"
    assert seen[0].headers["X-App-Id"] == "1234"
    assert json.loads(seen[1].content) == {"searchWords": "t14s", "pageNumber": 2}


def test_search_respects_max_pages():
    pages = [[item_json(1)], [item_json(2)]]
    items = list(api.search({}, max_pages=1, client=mock_client(pages)))
    assert [it["id"] for it in items] == [1]


def test_search_errors_raise():
    with pytest.raises(RuntimeError, match="Invalid"):
        api.parse_search_response({"items": [], "errors": [{"code": "x", "message": "Invalid"}]})


def test_http_error_shows_body():
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401, text="bad key")))
    with pytest.raises(RuntimeError, match="401.*bad key"):
        api.search_page({"searchWords": "x"}, client=c)


def test_no_soap_left_in_source():
    src = "".join(f.read_text() for f in Path(api.__file__).parent.glob("*.py")).lower()
    for needle in ("soap", ".asmx", "/v3/", "wsdl"):
        assert needle not in src, needle


def test_price_prefers_buy_now_then_next_bid():
    assert price({"buyItNowPrice": 4500, "nextBid": 100}) == 4500
    assert price({"buyItNowPrice": 0, "nextBid": 1500}) == 1500


def test_format_item():
    out = format_item({"buyItNowPrice": 0, "nextBid": 1500, "bidCount": 3,
                       "endDate": "2026-10-01T20:00:00", "shortDescription": "T14s",
                       "itemUrl": "https://x"})
    assert "1 500 kr" in out and "3 bud" in out and "2026-10-01 20:00" in out


def test_missing_credentials_is_a_clear_error(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("TRADERA_APP_ID")
    monkeypatch.delenv("TRADERA_APP_KEY")
    monkeypatch.setattr(api, "CONFIG_FILE", tmp_path / "env")
    assert main(["search", "x"]) == 1
    assert "api.tradera.com/register" in capsys.readouterr().err


def test_credentials_from_config_file(monkeypatch, tmp_path):
    monkeypatch.delenv("TRADERA_APP_ID")
    monkeypatch.delenv("TRADERA_APP_KEY")
    f = tmp_path / "env"
    f.write_text("# comment\nTRADERA_APP_ID=42\nTRADERA_APP_KEY=abc\n")
    monkeypatch.setattr(api, "CONFIG_FILE", f)
    assert api.credentials() == ("42", "abc")


@pytest.mark.live
def test_live_search():
    items = list(api.search({"searchWords": "thinkpad", "itemsPerPage": 5}))
    assert items and "itemUrl" in items[0]
