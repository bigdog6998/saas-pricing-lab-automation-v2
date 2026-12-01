from src import config

def test_all_automation_permissions_are_disabled_by_default():
    assert config.AUTOMATION_ENABLED is False
    assert config.ALLOW_AUTOPUBLISH is False
    assert config.ALLOW_AUTOUPDATE is False
    assert config.ALLOW_OUTREACH is False
