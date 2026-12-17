import pytest

from lattice import config


def test_without_a_config_file_one_site_comes_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("LATTICE_CONFIG", str(tmp_path / "missing.yaml"))
    monkeypatch.setenv("HA_URL", "http://ha.local:8123")
    monkeypatch.setenv("HA_TOKEN", "t0k")
    monkeypatch.delenv("LATTICE_SITE", raising=False)
    c = config.load()
    assert c.default_site == "home" and list(c.sites) == ["home"]
    assert c.sites["home"].ha_url == "http://ha.local:8123" and c.sites["home"].ha_token == "t0k"


def test_a_config_file_names_sites_and_where_their_secrets_are(monkeypatch, tmp_path):
    p = tmp_path / "config.yaml"
    p.write_text("""
default_site: lake
sites:
  lake:
    label: Lake
    home_assistant: {url: "http://192.0.2.20/", link: "https://ha.example.net"}
    proxmox: {bucket: proxmox, link: "https://192.0.2.177:8006"}
  hewie:
    home_assistant: {url: "http://192.0.2.31", token_env: HEWIE_HA_TOKEN}
influxdb: {url: "http://192.0.2.22:8086", org: home, bucket: homeassistant}
ui:
  nav: [{label: Grafana, url: "https://grafana.example.net"}]
  thing_link: "https://grafana.example.net/d/device/device?var-device={label}"
""")
    monkeypatch.setenv("LATTICE_CONFIG", str(p))
    monkeypatch.setenv("HEWIE_HA_TOKEN", "secret")
    c = config.load()
    assert c.default_site == "lake" and c.site_keys == ["lake", "hewie"]
    assert c.sites["lake"].ha_url == "http://192.0.2.20" and c.sites["lake"].ha_token_env == "LAKE_HA_TOKEN"
    assert c.sites["hewie"].label == "Hewie" and c.sites["hewie"].ha_token == "secret"
    pub = c.public()
    assert pub["sites"]["lake"]["ha"] == "https://ha.example.net" and pub["sites"]["hewie"]["ha"] == "http://192.0.2.31"
    assert "secret" not in repr(pub)


@pytest.mark.parametrize("bad, why", [
    ({"sites": {}}, "at least one site"),
    ({"sites": {"shared": {}}}, "isn't 'shared'"),
    ({"sites": {"Home": {}}}, "lowercase"),
    ({"sites": {"home": {}}, "default_site": "cabin"}, "default_site"),
    ({"sites": {"home": {}}, "extra": 1}, "unknown key extra"),
    ({"sites": {"home": {}}, "ui": {"nav": [{"label": "x"}]}}, "ui.nav"),
])
def test_bad_configs_say_what_is_wrong(bad, why):
    with pytest.raises(ValueError, match=why):
        config.parse(bad)
