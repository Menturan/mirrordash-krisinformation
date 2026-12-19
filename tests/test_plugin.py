import asyncio
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from mirrordash_krisinformation.plugin import URL, KrisinformationModule, current, when

# The API's answer, as it looks today (camelCase field names)
API_DATA = [
    {"identifier": "12345", "headline": "Viktigt meddelande till allmänheten", "preamble": "Det brinner i en industrilokal...",
     "published": "2026-07-07T21:00:00+02:00", "web": "https://krisinformation.se/nyheter/1"},
    {"identifier": "67890", "headline": "Vägar avstängda på grund av översvämning", "preamble": "E6 avstängd...",
     "published": "2026-07-07T21:15:00+02:00", "web": "https://krisinformation.se/nyheter/2"},
    {"identifier": "3", "headline": "Tredje", "preamble": "", "published": "", "web": ""},
]


def module(answer, **config):
    m = KrisinformationModule({"globals": {"language": "sv"}, **config})
    m.fetch_json = AsyncMock(return_value=answer)
    m.render_template = MagicMock(return_value="<div>Mock Render</div>")
    m.translate = lambda key, default: default
    return m


def test_module_initialization():
    m = KrisinformationModule({"interval": 15, "globals": {"language": "en"}})
    assert m.name == "mirrordash_krisinformation"
    assert m.interval == 15
    assert m.language == "en"


def test_alerts_from_the_api():
    m = module((API_DATA, None), county="01", max_items=2)
    asyncio.run(m.render())
    m.fetch_json.assert_awaited_once_with(URL, params={"format": "json", "language": "sv", "counties": "01"})
    alerts = m.render_template.call_args.kwargs["alerts"]
    assert [a["headline"] for a in alerts] == ["Viktigt meddelande till allmänheten", "Vägar avstängda på grund av översvämning"]
    assert len(alerts) == 2 and all(a["time"] for a in alerts)
    assert m.render_template.call_args.kwargs["error"] is None


def test_last_answer_is_shown_when_offline_and_error_without_one():
    m = module((API_DATA, "offline"))
    asyncio.run(m.render())
    assert len(m.render_template.call_args.kwargs["alerts"]) == 3
    assert m.render_template.call_args.kwargs["error"] is None

    m = module((None, "offline"))
    asyncio.run(m.render())
    assert m.render_template.call_args.kwargs["alerts"] == []
    assert m.render_template.call_args.kwargs["error"] == "Error loading crisis alerts"


def test_today_shows_the_time_older_how_many_days_ago():
    translate = lambda key, default: default
    published = datetime(2026, 11, 3, 12, 33).astimezone()  # 12:33 in the mirror's time zone
    stamp = published.isoformat()
    assert when(stamp, date(2026, 11, 3), translate) == "12:33"
    assert when(stamp, date(2026, 11, 4), translate) == "Yesterday"
    assert when(stamp, date(2026, 11, 8), translate) == "5 days ago"
    assert when("", date(2026, 11, 8), translate) == ""


def test_preferred_width_is_declared_in_rem():
    import json
    from pathlib import Path
    import mirrordash_krisinformation
    schema = json.loads((Path(mirrordash_krisinformation.__file__).parent / "config_schema.json").read_text())
    assert schema["preferred_width"] == "24rem"
    assert "width_percent" not in schema["properties"]


def test_text_alignment_is_left_unless_set_to_center_or_right():
    for config, shown in [({}, "left"), ({"align": "center"}, "center"), ({"align": "right"}, "right"), ({"align": "bogus"}, "left")]:
        m = module((API_DATA, None), **config)
        asyncio.run(m.render())
        assert m.render_template.call_args.kwargs["align"] == shown


def test_hide_when_empty_renders_nothing_without_alerts():
    m = module(([], None), hide_when_empty=True)
    assert asyncio.run(m.render()) == ""
    m.render_template.assert_not_called()


def test_hide_when_empty_still_shows_alerts_and_errors():
    m = module((API_DATA, None), hide_when_empty=True)
    assert asyncio.run(m.render()) == "<div>Mock Render</div>"
    assert len(m.render_template.call_args.kwargs["alerts"]) == 3

    m = module((None, "offline"), hide_when_empty=True)
    assert asyncio.run(m.render()) == "<div>Mock Render</div>"
    assert m.render_template.call_args.kwargs["error"] == "Error loading crisis alerts"


def test_empty_card_is_shown_by_default():
    m = module(([], None))
    assert asyncio.run(m.render()) == "<div>Mock Render</div>"


def test_hide_after_drops_alerts_by_their_last_update():
    now = datetime(2026, 12, 17, 12, 0).astimezone()
    stamp = lambda **ago: (now - timedelta(**ago)).isoformat()
    items = [
        {"identifier": "over", "published": stamp(hours=25), "updated": stamp(hours=24)},
        {"identifier": "updated", "published": stamp(days=9), "updated": stamp(hours=23)},
        {"identifier": "pinned", "published": stamp(days=9), "updated": stamp(days=9), "isPinned": True},
        {"identifier": "only published", "published": stamp(days=2)},
        {"identifier": "no time", "published": ""},
    ]
    kept = lambda days: [item["identifier"] for item in current(items, days, now)]
    assert kept(0) == [item["identifier"] for item in items]
    assert kept(1) == ["updated", "pinned", "no time"]
    assert kept(3) == ["over", "updated", "pinned", "only published", "no time"]
    assert current(None, 1, now) == []


def test_an_old_alert_gives_its_place_to_a_newer_one_and_hides_the_card_when_it_was_the_last():
    old = {"headline": "old", "published": "2020-01-01T12:00:00+01:00"}
    m = module(([old, {"headline": "pinned", "published": "2020-01-01T12:00:00+01:00", "isPinned": True}], None),
               hide_after_days=1, max_items=1)
    asyncio.run(m.render())
    assert [a["headline"] for a in m.render_template.call_args.kwargs["alerts"]] == ["pinned"]
    m = module(([old], None), hide_after_days=1, hide_when_empty=True)
    assert asyncio.run(m.render()) == ""
    m = module((None, "offline"), hide_after_days=1, hide_when_empty=True)
    asyncio.run(m.render())  # a failed fetch still shows
    assert m.render_template.call_args.kwargs["error"] == "Error loading crisis alerts"
