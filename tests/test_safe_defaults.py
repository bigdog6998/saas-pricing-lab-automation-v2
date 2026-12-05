import importlib

from src import config


def test_all_automation_permissions_are_disabled_by_default(monkeypatch):
    setting_names = [
        "AUTOMATION_ENABLED",
        "ALLOW_AUTOPUBLISH",
        "ALLOW_AUTOUPDATE",
        "ALLOW_OUTREACH",
    ]

    for name in setting_names:
        monkeypatch.delenv(name, raising=False)

    importlib.reload(config)

    assert config.AUTOMATION_ENABLED is False
    assert config.ALLOW_AUTOPUBLISH is False
    assert config.ALLOW_AUTOUPDATE is False
    assert config.ALLOW_OUTREACH is False

