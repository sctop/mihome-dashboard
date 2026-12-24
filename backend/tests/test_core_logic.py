from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.api.system import filter_chart_legends, merge_ui_preferences
from app.core.security import (
    create_session_token,
    decode_session_token,
    decrypt_credentials,
    encrypt_credentials,
    hash_password,
    verify_password,
)
from app.miot.oauth_client import (
    XiaomiOAuthClient,
    _format_oauth_token_error,
    build_oauth_authorize_url,
    extract_code_from_callback,
    mqtt_broker_host,
    oauth_api_host,
)
from app.miot.rc4 import decrypt_rc4, encrypt_rc4, generate_nonce, signed_nonce
from app.miot.spec_registry import classify_device_category, spec_registry
from app.services.calibration_service import parse_xiaomi_stat_value
from app.services.export_service import format_bytes_pretty, format_timestamp, parse_timezone
from app.services.query_service import choose_bucket_source
from app.services.rollup_service import ceil_utc_hour, floor_utc_hour
from app.services.tariff_service import calculate_tariff_cost, compute_tier_surcharge


def test_password_and_credentials_crypto():
    pw_hash = hash_password("SuperSecret123!")
    assert verify_password(pw_hash, "SuperSecret123!") is True
    assert verify_password(pw_hash, "wrong") is False

    creds = {"access_token": "tok_abc", "refresh_token": "ref_xyz", "user_id": "10001"}
    enc = encrypt_credentials(creds)
    assert b"tok_abc" not in enc
    assert decrypt_credentials(enc) == creds

    jwt_tok = create_session_token("admin", token_version=3)
    payload = decode_session_token(jwt_tok)
    assert payload is not None
    assert payload["sub"] == "admin"
    assert payload["ver"] == 3


def test_rc4_roundtrip():
    import base64

    ssecurity = base64.b64encode(b"0123456789abcdef").decode("ascii")
    nonce = generate_nonce(1700000000000)
    sn = signed_nonce(ssecurity, nonce)
    plain = '{"params":[{"did":"123","siid":3,"piid":1}]}'
    cipher = encrypt_rc4(sn, plain)
    assert cipher != plain
    decrypted = decrypt_rc4(sn, cipher).decode("utf-8")
    assert decrypted == plain


def test_oauth_url_and_callback_extraction():
    assert oauth_api_host("cn") == "https://ha.api.io.mi.com"
    assert oauth_api_host("sg") == "https://sg.ha.api.io.mi.com"
    assert oauth_api_host("de") == "https://de.ha.api.io.mi.com"
    assert mqtt_broker_host("cn") == "cn-ha.mqtt.io.mi.com"
    assert mqtt_broker_host("sg") == "sg-ha.mqtt.io.mi.com"

    url, state, device_id = build_oauth_authorize_url()
    assert "account.xiaomi.com/oauth2/authorize" in url
    assert state in url
    assert device_id.startswith("ha.")
    assert device_id in url

    # Reject accidentally pasting the pre-login authorize URL
    with pytest.raises(ValueError, match="登录前的授权页地址"):
        extract_code_from_callback(url)

    code, st = extract_code_from_callback(
        f"http://homeassistant.local:8123/?code=MI_CODE_9981&state={state}"
    )
    assert code == "MI_CODE_9981"
    assert st == state

    raw_code, raw_st = extract_code_from_callback("DIRECT_CODE_777")
    assert raw_code == "DIRECT_CODE_777"
    assert raw_st is None

    err_msg = _format_oauth_token_error(
        {"code": -6, "result": {"error": 96013, "error_description": "invalid authorization code"}}
    )
    assert "96013" in err_msg

    # Verify ha.api.io.mi.com strict no-space Bearer header format
    client = XiaomiOAuthClient({"access_token": "tok_12345", "client_id": "2882303761520251711"})
    hdrs = client._headers()
    assert hdrs["Authorization"] == "Bearertok_12345"
    assert hdrs["X-Client-BizId"] == "haapi"
    assert hdrs["X-Client-AppId"] == "2882303761520251711"


def test_miot_spec_parsing_and_category():
    sample_spec = {
        "type": "urn:miot-spec-v2:device:outlet:0000A002:cuco-v3:1",
        "services": [
            {
                "iid": 1,
                "type": "urn:miot-spec-v2:service:device-information:00007801:cuco-v3:1",
                "description": "Device Information",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:manufacturer:00000001", "format": "string", "access": ["read"]}
                ],
            },
            {
                "iid": 2,
                "type": "urn:miot-spec-v2:service:switch:0000780C:cuco-v3:1",
                "description": "Switch",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:on:00000006", "format": "bool", "access": ["read", "write", "notify"]}
                ],
            },
            {
                "iid": 3,
                "type": "urn:miot-spec-v2:service:power-consumption:0000780E:cuco-v3:1",
                "description": "Power Consumption",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:electric-power:00000066", "format": "float", "unit": "watt", "access": ["read", "notify"]},
                    {"iid": 2, "type": "urn:miot-spec-v2:property:power-consumption:0000002F", "format": "float", "unit": "kWh", "access": ["read"]},
                    {"iid": 3, "type": "urn:miot-spec-v2:property:power-consumption-accumulation-way:00000183", "format": "bool", "access": ["read", "notify"]},
                ],
            },
            {
                "iid": 4,
                "type": "urn:miot-spec-v2:service:air-conditioner:0000780F:test:1",
                "description": "Air Conditioner",
                "properties": [
                    {"iid": 1, "type": "urn:miot-spec-v2:property:target-temperature:00000021", "format": "float", "unit": "celsius", "access": ["read"]},
                ],
            },
        ],
    }
    props = spec_registry.parse_spec_json(sample_spec)
    by_key = {p.prop_key: p for p in props}
    assert by_key["on"].semantic_role == "switch_state"
    assert by_key["electric-power"].semantic_role == "power"
    assert by_key["power-consumption"].semantic_role == "energy"
    assert by_key["power-consumption"].unit == "kWh"
    # Boolean config flag must NOT be classified as energy or auto-polled
    assert by_key["power-consumption-accumulation-way"].semantic_role == "generic"
    assert by_key["power-consumption-accumulation-way"].recommended_poll is False
    # AC setpoint must NOT be mixed into ambient room temperature
    assert by_key["target-temperature"].semantic_role == "target_temperature"
    assert classify_device_category("cuco.plug.v3", sample_spec["type"], props) == "power"


def test_tariff_overnight_tou_and_tiers():
    tou_rules = [
        {"name": "peak", "label": "峰时", "start": "08:00", "end": "22:00", "rate": 0.60},
        {"name": "valley", "label": "谷时", "start": "22:00", "end": "08:00", "rate": 0.30},
    ]
    tier_rules = {
        "period": "yearly",
        "tiers": [
            {"upto_kwh": 100, "extra_rate": 0.0},
            {"upto_kwh": 200, "extra_rate": 0.10},
            {"upto_kwh": None, "extra_rate": 0.30},
        ],
    }

    # Test midnight wrap-around matching (23:30 and 03:00 should both match valley)
    dt_night = datetime(2026, 6, 1, 15, 30, tzinfo=timezone.utc)  # 23:30 Asia/Shanghai
    dt_early = datetime(2026, 6, 1, 19, 0, tzinfo=timezone.utc)   # 03:00 Asia/Shanghai
    dt_noon = datetime(2026, 6, 1, 4, 0, tzinfo=timezone.utc)     # 12:00 Asia/Shanghai

    res = calculate_tariff_cost(
        hourly_buckets=[
            (dt_noon, 10.0),   # 10 * 0.60 = 6.00
            (dt_night, 10.0),  # 10 * 0.30 = 3.00
            (dt_early, 10.0),  # 10 * 0.30 = 3.00
        ],
        mode="tou_tiered",
        flat_rate=0.55,
        tou_rules=tou_rules,
        tier_rules=tier_rules,
        tz_name="Asia/Shanghai",
        prior_cumulative_kwh=90.0,  # 10 kWh in tier1 (0), 20 kWh in tier2 (+0.10 => +2.00)
    )
    assert res.total_kwh == pytest.approx(30.0)
    assert res.base_cost == pytest.approx(12.0)
    assert res.tier_surcharge == pytest.approx(2.0)
    assert res.total_cost == pytest.approx(14.0)
    assert res.tier_level == 2

    # Tier boundary crossing into tier 3
    surcharge, lvl = compute_tier_surcharge(50.0, prior_cumulative_kwh=180.0, tier_rules=tier_rules)
    # 20 kWh at +0.10 (=2.0) + 30 kWh at +0.30 (=9.0) = 11.0
    assert surcharge == pytest.approx(11.0)
    assert lvl == 3


def test_parse_xiaomi_cloud_stat_values():
    assert parse_xiaomi_stat_value("[1.25]") == pytest.approx(1.25)
    assert parse_xiaomi_stat_value([2.5]) == pytest.approx(2.5)
    assert parse_xiaomi_stat_value("3.75") == pytest.approx(3.75)
    assert parse_xiaomi_stat_value(4.0) == pytest.approx(4.0)
    assert parse_xiaomi_stat_value({"value": "[0.42]"}) == pytest.approx(0.42)
    assert parse_xiaomi_stat_value("") is None
    assert parse_xiaomi_stat_value(None) is None


def test_cagg_routing_and_hour_boundaries():
    now = datetime(2026, 12, 22, 16, 35, 12, tzinfo=timezone.utc)
    assert floor_utc_hour(now) == datetime(2026, 12, 22, 16, 0, 0, tzinfo=timezone.utc)
    assert ceil_utc_hour(now) == datetime(2026, 12, 22, 17, 0, 0, tzinfo=timezone.utc)
    exact = datetime(2026, 12, 22, 16, 0, 0, tzinfo=timezone.utc)
    assert ceil_utc_hour(exact) == exact

    # Auto bucket routing picks real-time CAGGs for medium/long ranges
    assert choose_bucket_source(now - timedelta(hours=1), now, "auto") == ("metric_samples", "raw")
    assert choose_bucket_source(now - timedelta(hours=6), now, "auto") == ("metric_samples_1m", "1 minute")
    assert choose_bucket_source(now - timedelta(days=2), now, "auto") == ("metric_samples_1m", "5 minutes")
    assert choose_bucket_source(now - timedelta(days=7), now, "auto") == ("metric_samples_1m", "30 minutes")
    assert choose_bucket_source(now - timedelta(days=30), now, "auto") == ("metric_samples_1h", "1 hour")
    assert choose_bucket_source(now - timedelta(days=180), now, "auto") == ("metric_samples_1d", "1 day")


def test_export_timezone_and_timestamp_formatting():
    tz_sh, norm_sh = parse_timezone("Asia/Shanghai")
    assert norm_sh == "Asia/Shanghai"
    tz_off, norm_off = parse_timezone("UTC+8")
    assert norm_off == "UTC+08:00"
    tz_neg, norm_neg = parse_timezone("UTC-05:30")
    assert norm_neg == "UTC-05:30"

    with pytest.raises(ValueError):
        parse_timezone("Mars/Olympus_Mons")

    dt = datetime(2026, 12, 22, 16, 5, 9, tzinfo=timezone.utc)
    assert format_timestamp(dt, tz_sh, "excel") == "2026-12-23 00:05:09"
    assert format_timestamp(dt, tz_off, "excel") == "2026-12-23 00:05:09"
    assert format_timestamp(dt, tz_sh, "iso") == "2026-12-23T00:05:09+08:00"
    assert format_timestamp(dt, tz_sh, "unix_s") == int(dt.timestamp())
    assert format_timestamp(dt, tz_sh, "unix_ms") == int(dt.timestamp()) * 1000
    assert format_bytes_pretty(2048) == "2.0 KB"


def test_merge_ui_preferences_section_field_semantics():
    current = {
        "energy": {"filter_open": True, "share_group_by": "room", "view_device_ids": ["d1"]},
        "analytics": {"heatmap_role": "power", "heatmap_devices_by_role": {"power": ["d1"], "temperature": ["t1"]}},
    }
    # Updating one field in energy preserves sibling fields and other sections
    step1 = merge_ui_preferences(current, {"energy": {"share_group_by": "device"}})
    assert step1["energy"] == {"filter_open": True, "share_group_by": "device", "view_device_ids": ["d1"]}
    assert step1["analytics"] == current["analytics"]

    # Replacing a nested dict field (e.g. removing 'power' on reset) replaces that field cleanly
    step2 = merge_ui_preferences(
        step1,
        {"analytics": {"heatmap_devices_by_role": {"temperature": ["t1"]}}},
    )
    assert step2["analytics"]["heatmap_role"] == "power"
    assert step2["analytics"]["heatmap_devices_by_role"] == {"temperature": ["t1"]}

    # Setting a nullable field back to None works
    step3 = merge_ui_preferences(step2, {"energy": {"view_device_ids": None}, "timeline": {"filter_open": False}})
    assert step3["energy"]["view_device_ids"] is None
    assert step3["timeline"] == {"filter_open": False}

    # chart_legends merges per chart key, deduplicates, and removes keys patched to None or []
    step4 = merge_ui_preferences(
        step3,
        {
            "chart_legends": {
                "dashboard:v1:chart-live-power": ["metric:1", "metric:2", "metric:1"],
                "energy:bar": ["special:total_cost"],
            }
        },
    )
    assert step4["chart_legends"] == {
        "dashboard:v1:chart-live-power": ["metric:1", "metric:2"],
        "energy:bar": ["special:total_cost"],
    }

    step5 = merge_ui_preferences(
        step4,
        {
            "chart_legends": {
                "dashboard:v1:chart-live-power": None,
                "analytics:overlay": ["metric:9:prev"],
            }
        },
    )
    assert step5["chart_legends"] == {
        "energy:bar": ["special:total_cost"],
        "analytics:overlay": ["metric:9:prev"],
    }

    step6 = merge_ui_preferences(step5, {"chart_legends": {"energy:bar": []}})
    assert step6["chart_legends"] == {"analytics:overlay": ["metric:9:prev"]}


def test_filter_chart_legends_prunes_stale_references():
    view_ok = "11111111-1111-1111-1111-111111111111"
    view_gone = "22222222-2222-2222-2222-222222222222"
    dev_ok = "33333333-3333-3333-3333-333333333333"
    dev_gone = "44444444-4444-4444-4444-444444444444"
    grp_ok = "55555555-5555-5555-5555-555555555555"
    room_ok = "66666666-6666-6666-6666-666666666666"
    home_ok = "77777777-7777-7777-7777-777777777777"

    raw = {
        f"dashboard:{view_ok}:chart-live-power": [
            "metric:10",
            "metric:999",  # deleted metric
            "metric:10:prev",
            f"group:{grp_ok}:prev",
            "group:not-a-uuid",
        ],
        f"dashboard:{view_ok}:removed-widget": ["metric:10"],
        f"dashboard:{view_gone}:chart-live-power": ["metric:10"],
        f"device:{dev_ok}:detail": ["metric:10", "metric:999"],
        f"device:{dev_gone}:detail": ["metric:10"],
        "energy:bar": [f"device:{dev_ok}", f"device:{dev_gone}", "special:total_cost", "special:other"],
        "energy:share:room": [f"room:{room_ok}", "room:88888888-8888-8888-8888-888888888888", f"home:{home_ok}"],
        "analytics:overlay": ["metric:999"],  # becomes empty -> entire chart dropped
    }

    cleaned = filter_chart_legends(
        raw,
        widgets_by_view={view_ok: {"chart-live-power"}},
        existing_device_ids={dev_ok},
        existing_metric_ids={10},
        existing_group_ids={grp_ok},
        existing_room_ids={room_ok},
        existing_home_ids={home_ok},
    )

    assert cleaned == {
        f"dashboard:{view_ok}:chart-live-power": ["metric:10", "metric:10:prev", f"group:{grp_ok}:prev"],
        f"device:{dev_ok}:detail": ["metric:10"],
        "energy:bar": [f"device:{dev_ok}", "special:total_cost", "special:other"],
        "energy:share:room": [f"room:{room_ok}", f"home:{home_ok}"],
    }
