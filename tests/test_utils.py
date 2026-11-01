from lib import utils


def test_fmt_duration_compact_and_bounded():
    assert utils.fmt_duration(0) == "0s"
    assert utils.fmt_duration(45_000) == "45s"
    assert utils.fmt_duration(432_000) == "7m 12s"
    assert utils.fmt_duration(3_723_000) == "1h 02m 03s"
    # Longest realistic value still fits the OLED's 16-char line.
    assert utils.fmt_duration(86_399_000) == "23h 59m 59s"
    assert len(utils.fmt_duration(86_399_000)) <= 16
    # Negative / clock skew is clamped, never a negative duration.
    assert utils.fmt_duration(-5) == "0s"


def test_auth_variables_valid():
    assert not utils.auth_variables_valid(None)
    assert not utils.auth_variables_valid({})
    good = {
        "SSIDS_PASSWORD": {"wifi": "password"},
        "BASE_URL": "https://babybuddy.example/api/",
        "AUTHORIZATION": {"Authorization": "Token abc"},
    }
    assert utils.auth_variables_valid(good)
    assert not utils.auth_variables_valid(
        {"SSIDS_PASSWORD": {}, "BASE_URL": "x", "AUTHORIZATION": {"Authorization": "t"}}
    )
    assert not utils.auth_variables_valid(
        {"SSIDS_PASSWORD": {"w": "p"}, "BASE_URL": "x", "AUTHORIZATION": {}}
    )


def test_retrieve_auth_variables_adds_scheme_and_caches(tmp_path):
    utils._secrets_cache = None
    path = tmp_path / "secrets.json"
    path.write_text('{"AUTHORIZATION": {"Authorization": "abc"}}')

    loaded = utils.retrieve_auth_variables(str(path))
    assert loaded["AUTHORIZATION"]["Authorization"] == "Token abc"

    # A later call is served from memory (the file on disk is ignored).
    path.write_text("this is not json")
    assert utils.retrieve_auth_variables(str(path)) is loaded

    utils._secrets_cache = None


def test_retrieve_auth_variables_does_not_double_prefix(tmp_path):
    utils._secrets_cache = None
    path = tmp_path / "secrets.json"
    path.write_text('{"AUTHORIZATION": {"Authorization": "Token abc"}}')

    loaded = utils.retrieve_auth_variables(str(path))
    assert loaded["AUTHORIZATION"]["Authorization"] == "Token abc"

    utils._secrets_cache = None
