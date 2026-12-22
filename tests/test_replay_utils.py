import json
import struct

from replay_utils import parse_replay_header, scan_replays


def write_replay(path, metadata):
    payload = json.dumps(metadata).encode("utf-8")
    path.write_bytes(struct.pack("<III", 1, 0, len(payload)) + payload)


def test_scan_replays_parses_header_and_resolves_own_ship(tmp_path):
    replay_path = tmp_path / "sample.wowsreplay"
    write_replay(
        replay_path,
        {
            "dateTime": "2026-01-02 03:04:05",
            "mapDisplayName": "Test Map",
            "matchGroup": "Random",
            "playerName": "TestPlayer",
            "playerVehicle": "Ship_Test",
            "duration": 1200,
            "vehicles": [
                {"relation": 0, "shipId": "123", "name": "TestPlayer"},
                {"relation": 1, "shipId": "456", "name": "OtherPlayer"},
            ],
        },
    )
    (tmp_path / "ignored.txt").write_text("not a replay", encoding="utf-8")

    rows = scan_replays(
        str(tmp_path),
        {"123": {"name": "Test Ship", "tier": 10, "type": "AirCarrier"}},
    )

    assert len(rows) == 1
    assert rows[0]["file_name"] == replay_path.name
    assert rows[0]["mapDisplayName"] == "Test Map"
    assert rows[0]["duration"] == 1200
    assert rows[0]["ship_name"] == "Test Ship"
    assert rows[0]["tier"] == 10
    assert rows[0]["ship_type"] == "CV"


def test_parse_replay_header_rejects_truncated_file(tmp_path):
    replay_path = tmp_path / "truncated.wowsreplay"
    replay_path.write_bytes(b"short")

    assert parse_replay_header(replay_path) == {}
