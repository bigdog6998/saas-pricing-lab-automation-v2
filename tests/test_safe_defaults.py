
import importlib

from src import config


SETTING_NAMES = [
    "AUTOMATION_ENABLED",
    "ALLOW_AUTOPUBLISH",
    "ALLOW_AUTOUPDATE",
    "ALLOW_OUTREACH",
    "ALLOW_WORDPRESS_DRAFTS",
]


def test_all_automation_permissions_are_disabled_by_default(monkeypatch):
    for name in SETTING_NAMES:
        monkeypatch.delenv(name, raising=False)

    importlib.reload(config)

    assert config.AUTOMATION_ENABLED is False
    assert config.ALLOW_AUTOPUBLISH is False
    assert config.ALLOW_AUTOUPDATE is False
    assert config.ALLOW_OUTREACH is False
    assert config.ALLOW_WORDPRESS_DRAFTS is False
    assert config.ALLOW_WORDPRESS_DRAFTS is False


def test_permissions_are_enabled_only_by_explicit_true(monkeypatch):
    for name in SETTING_NAMES:
        monkeypatch.setenv(name, "true")

    importlib.reload(config)

    assert config.AUTOMATION_ENABLED is True
    assert config.ALLOW_AUTOPUBLISH is True
    assert config.ALLOW_AUTOUPDATE is True
    assert config.ALLOW_OUTREACH is True
    assert config.ALLOW_WORDPRESS_DRAFTS is True


def test_non_true_values_do_not_enable_permissions(monkeypatch):
    for name in SETTING_NAMES:
        monkeypatch.setenv(name, "yes")

    importlib.reload(config)

    assert config.AUTOMATION_ENABLED is False
    assert config.ALLOW_AUTOPUBLISH is False
    assert config.ALLOW_AUTOUPDATE is False
    assert config.ALLOW_OUTREACH is False


