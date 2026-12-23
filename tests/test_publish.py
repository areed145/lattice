"""Lattice's events on Relay (Ops OS #9): the event and review tables are the outbox, sent in order through Relay."""
from lattice.publish import Publisher, RelayConfig, entity_message

CRM = {"kinds": {"person": {}}, "identifiers": {"email": {"normalize": ["lower"], "unique": True},
                                                 "name": {"match": "suggest", "normalize": ["lower", "alnum"]}}}


class FakeRelay:
    """Relay's POST /api/publish, recording what it was sent; down when told to be."""

    def __init__(self):
        self.got, self.down = [], False

    def post(self, url, json, headers, timeout):
        class R:
            status_code, text = (503, "not connected to NATS") if self.down else (200, "{}")

        if not self.down:
            assert url == "http://relay:8096/api/publish" and headers == {"Authorization": "Bearer t"}
            self.got.append(json)
        return R()


def test_events_go_to_relay_in_order_and_resume_after_an_outage(store, monkeypatch):
    monkeypatch.setenv("RELAY_TOKEN", "t")
    store.set_ontology("crm", CRM)
    relay = FakeRelay()
    pub = Publisher(store, RelayConfig(url="http://relay:8096", namespaces=["crm"]), session=relay)
    store.put_records("crm", [{"key": "1", "kind": "person", "name": "Ana Trujillo", "identifiers": {"email": "a@x.example"}},
                              {"key": "2", "kind": "person", "name": "Ana Trujillo"}], source="crm")
    assert pub.publish_once() >= 2
    kinds = [m["kind"] for m in relay.got]
    assert kinds.count("lattice.entity.minted") == 2
    minted = next(m for m in relay.got if m["kind"] == "lattice.entity.minted")
    assert minted["service"] == "lattice" and minted["data"]["namespace"] == "crm"
    assert minted["entities"] == [minted["data"]["id"]] and minted["entities"][0].startswith("lt-")
    assert pub.publish_once() == 0  # nothing new: nothing sent twice

    # Relay is down while two records join: nothing is lost, and it all goes when Relay is back.
    relay.down = True
    store.put_records("crm", [{"key": "2", "kind": "person", "name": "Ana Trujillo", "identifiers": {"email": "A@x.example"}}],
                      source="crm")
    try:
        pub.publish_once()
    except RuntimeError as e:
        assert "503" in str(e)
    relay.down = False
    before = len(relay.got)
    assert pub.publish_once() >= 1
    merged = [m for m in relay.got[before:] if m["kind"] == "lattice.entity.merged"]
    assert len(merged) == 1 and len(merged[0]["entities"]) == 2
    seqs = [m["data"]["seq"] for m in relay.got if m["kind"].startswith("lattice.entity.")]
    assert seqs == sorted(seqs)
    assert pub.status()["cursors"]["crm"]["event"] == seqs[-1]


def test_entity_message_lists_every_id():
    m = entity_message("home", {"seq": 7, "at": 0.0, "type": "split", "id": "lt-aaaaaa", "into": ["lt-bbbbbb", "lt-cccccc"]})
    assert m["kind"] == "lattice.entity.split" and m["entities"] == ["lt-aaaaaa", "lt-bbbbbb", "lt-cccccc"]
    assert m["time"].startswith("1970-01-01T00:00:00")


def test_review_message():
    from lattice.publish import review_message

    m = review_message("home", {"seq": 3, "at": 0.0, "change": "open", "a": "lt-aaaaaa", "b": "lt-bbbbbb",
                                "key": "lt-aaaaaa|lt-bbbbbb", "score": 0.91, "kind": "suggest", "a_name": "A", "b_name": "B"})
    assert m["kind"] == "lattice.review.added" and m["entities"] == ["lt-aaaaaa", "lt-bbbbbb"]
    assert m["data"]["score"] == 0.91 and m["data"]["a_name"] == "A"


def test_relay_config_is_checked():
    import pytest

    from lattice import config

    assert config.parse({"relay": {"url": "http://relay:8096", "namespaces": ["home"]}}).relay["url"] == "http://relay:8096"
    with pytest.raises(ValueError, match="relay"):
        config.parse({"relay": {"nope": 1}})


def test_the_lake_deployment_still_runs_open_with_a_blank_token(monkeypatch):
    from pathlib import Path

    from lattice import config

    monkeypatch.setenv("LATTICE_TOKEN", "")
    monkeypatch.delenv("LATTICE_CONSOLE_SIGN_IN", raising=False)
    cfg = config.load(str(Path(__file__).parent.parent / "deploy" / "lattice.lake.yaml"))
    assert not cfg.auth_on and not cfg.console.sign_in


def test_the_lake_deployment_publishes_to_the_hub_on_its_network():
    from pathlib import Path

    import yaml

    from lattice import config

    deploy = Path(__file__).parent.parent / "deploy"
    cfg = config.load(str(deploy / "lattice.lake.yaml"))
    assert cfg.relay == {"url": "http://relay:8096", "token_env": "RELAY_TOKEN", "namespaces": ["home"]}
    compose = yaml.safe_load((deploy / "docker-compose.lake.yml").read_text())
    assert compose["networks"]["relay"]["external"] is True      # the hub's network, where Relay looks for "lattice"
    assert compose["services"]["lattice"]["networks"] == ["relay"]
    # Compose refuses to start it while the token is blank or missing: ":?" is an error for both
    assert compose["services"]["lattice"]["environment"]["LATTICE_TOKEN"].startswith("${LATTICE_TOKEN:?")
    env = (deploy / "lake.env.example").read_text()
    assert f"{cfg.token_env}=" in env and "RELAY_TOKEN=" in env
