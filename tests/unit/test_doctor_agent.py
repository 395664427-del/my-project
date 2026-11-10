"""`doctor agent`：只读诊断的聚合、顺序与四态语义。"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent import doctor


def _settings(tmp_path) -> SimpleNamespace:
    return SimpleNamespace(
        var_dir=str(tmp_path), investigation_enabled=True,
        investigation_default_mode=False, investigation_route_mode="legacy",
        model_url_allowed_hosts="",
    )


def _stub(monkeypatch, name, result):
    monkeypatch.setattr(doctor, name, lambda *a, **k: result)


def test_report_has_all_checks_in_order(tmp_path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    _stub(monkeypatch, "_check_db", [doctor._check("db_schema", "ok", "db", "db")])
    _stub(monkeypatch, "_check_gateway", [doctor._check("gateway", "ok", "gw", "gw")])
    _stub(monkeypatch, "_check_endpoint", [doctor._check("endpoint", "ok", "ep", "ep")])
    _stub(monkeypatch, "_check_vision", [doctor._check("vision", "ok", "v", "v")])
    _stub(monkeypatch, "_check_weights", [doctor._check("weights", "ok", "w", "w")])
    _stub(monkeypatch, "_check_frame_cache", [doctor._check("frame_cache", "ok", "c", "c")])
    _stub(monkeypatch, "_check_index", [doctor._check("index", "info", "i", "i")])
    _stub(monkeypatch, "_check_harness_search", [doctor._check("harness_search", "degraded", "h", "h")])
    _stub(monkeypatch, "_check_asr", [doctor._check("asr", "info", "a", "a")])
    report = doctor.run(settings)
    assert [c["id"] for c in report["checks"]] == list(doctor.CHECKS)
    assert report["ok"] is True and report["degraded"] == 1


def test_blocking_makes_report_not_ok(tmp_path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    _stub(monkeypatch, "_check_db", [doctor._check("db_schema", "ok", "db", "db")])
    _stub(monkeypatch, "_check_gateway", [doctor._check("gateway", "blocked", "no", "no")])
    for name in ("_check_endpoint", "_check_vision", "_check_weights", "_check_frame_cache",
                 "_check_index", "_check_harness_search", "_check_asr"):
        _stub(monkeypatch, name, [])
    _stub(monkeypatch, "_check_investigation", [doctor._check("investigation", "info", "x", "x")])
    report = doctor.run(settings)
    assert report["ok"] is False and report["blocking"] == 1


def test_weights_absent_is_degraded(tmp_path) -> None:
    result = doctor._check_weights(tmp_path)
    assert result[0]["status"] == "degraded"
    model_dir = tmp_path / "models" / "yolox"
    model_dir.mkdir(parents=True)
    (model_dir / "yolox_s.onnx").write_bytes(b"onnx")
    assert doctor._check_weights(tmp_path)[0]["status"] == "ok"


def test_investigation_legacy_is_info_shadow_is_ok(tmp_path) -> None:
    legacy = SimpleNamespace(investigation_enabled=True, investigation_mode="legacy",
                             investigation_default_mode=False)
    shadow = SimpleNamespace(investigation_enabled=True, investigation_mode="shadow",
                             investigation_default_mode=True)
    assert doctor._check_investigation(legacy)[0]["status"] == "info"
    assert doctor._check_investigation(shadow)[0]["status"] == "ok"
    # 旧布尔 true 在医生里不作为真相；mode 是唯一口径。
    assert doctor._check_investigation(shadow)[0]["evidence"]["mode"] == "shadow"


def test_gateway_credential_error_is_blocking(monkeypatch) -> None:
    from panoptes.llm import credentials

    class Boom(Exception):
        pass

    def raise_it():
        raise credentials.CredentialError("no key")

    monkeypatch.setattr(credentials, "get_gateway", raise_it)
    result = doctor._check_gateway(None)
    assert result[0]["status"] == "blocked"


def test_render_marks_statuses(tmp_path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    _stub(monkeypatch, "_check_db", [doctor._check("db_schema", "ok", "数据库正常", "db ok")])
    for name in ("_check_gateway", "_check_endpoint", "_check_vision", "_check_weights",
                 "_check_frame_cache", "_check_index", "_check_harness_search",
                 "_check_asr", "_check_investigation"):
        _stub(monkeypatch, name, [])
    text = doctor.render(doctor.run(settings))
    assert "✔ [db_schema]" in text
    assert "无阻断项" in text
