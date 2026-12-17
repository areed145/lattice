from lattice.publish import lines
from lattice.resolve import Device, Guest, resolve
from lattice.sources import ha_devices, ledger_update
from lattice.suggest import suggest

MODEL = {
    "things": [{"id": "nuc", "label": "NUC · Proxmox", "members": ["proxmox:pve"]},
               {"id": "switch", "label": "Switch"},
               {"id": "ha", "label": "Home Assistant", "members": ["@Home Assistant Core", "proxmox:homeassistant"]}],
    "links": [["nuc", "switch", "ethernet"]],
    "observers": ["ping"],
    "services": {"parent": "ha", "conn": "service"},
}


def dev(id, name, integration="x", **kw):
    return Device(id=id, name=name, integration=integration, **kw)


def things_by_label(g):
    return {t["label"]: t for t in g["things"]}


def test_same_name_is_one_thing_and_model_thing_takes_its_namesakes():
    g = resolve(MODEL, [dev("a1", "NUC · Proxmox", "ping"), dev("a2", "nuc proxmox", "tailscale"), dev("b1", "Kitchen", "ecobee")], [Guest("pve", "node")])
    t = things_by_label(g)
    assert {m["key"] for m in t["NUC · Proxmox"]["members"]} == {"a1", "a2", "pve"}
    assert t["NUC · Proxmox"]["pve"] == "pve"
    assert t["NUC · Proxmox"]["kind"] == "infrastructure"


def test_not_aliases_splits_a_same_name_pair():
    m = dict(MODEL, not_aliases=[["ha:k1", "ha:k2"]])
    g = resolve(m, [dev("k1", "Kitchen", "ecobee"), dev("k2", "Kitchen", "hue")], [])
    assert sum(1 for t in g["things"] if t["label"] == "Kitchen") == 2


def test_alias_merges_differently_named_devices():
    m = dict(MODEL, aliases=[["ha:n1", "ha:n2"]])
    g = resolve(m, [dev("n1", "UGREEN NAS", "glances"), dev("n2", "DXP4800", "ugreen")], [])
    nas = [t for t in g["things"] if any(x["key"] == "n1" for x in t["members"])][0]
    assert {x["key"] for x in nas["members"]} == {"n1", "n2"}


def test_proxmox_guests_run_on_the_node_and_join_their_thing():
    g = resolve(MODEL, [dev("h1", "Home Assistant Core", "hassio")], [Guest("pve", "node"), Guest("homeassistant", "qemu", "100"), Guest("frigate", "lxc", "113")])
    edges = {(e["s"], e["t"], e["conn"]) for e in g["edges"]}
    assert ("ha", "nuc", "runs on") in edges
    assert ("pve:frigate", "nuc", "runs on") in edges             # a guest nothing else knows still shows
    assert things_by_label(g)["Home Assistant"]["pve"] == "homeassistant"


def test_name_rule_survives_a_rename_through_memory():
    m = dict(MODEL, devices={"@Abode Alarm": ["switch", "ethernet"]})
    g1 = resolve(m, [dev("ab", "Abode Alarm", "abode")], [])
    g2 = resolve(m, [dev("ab", "Abode Gateway", "abode")], [], g1["memory"])
    abode = [t for t in g2["things"] if t["label"] == "Abode Gateway"][0]
    assert any(e["s"] == abode["id"] and e["t"] == "switch" for e in g2["edges"])
    assert g2["renamed"] == [{"ref": "@Abode Alarm", "now": "Abode Gateway", "id": "ab"}]


def test_observers_add_no_links_and_unresolved_refs_are_reported():
    m = dict(MODEL, links=MODEL["links"] + [["@Nope", "switch", "ethernet"]])
    g = resolve(m, [dev("p1", "Mac mini", "ping")], [])
    mac = things_by_label(g)["Mac mini"]
    assert not any(mac["id"] in (e["s"], e["t"]) for e in g["edges"])
    assert {"where": "links", "ref": "@Nope"} in g["unresolved"]


def test_ledger_keeps_former_entity_ids_for_history():
    ledger = ledger_update({}, [{"id": "r1", "entity_id": "sensor.old_temp", "device_id": "d1"}], now=1)
    ledger = ledger_update(ledger, [{"id": "r1", "entity_id": "sensor.new_temp", "device_id": "d1"}], now=2)
    raw = {"devices": [{"id": "d1", "name": "Office", "config_entries": ["c1"], "connections": [["mac", "AA:BB"]]}],
           "entities": [{"id": "r1", "entity_id": "sensor.new_temp", "device_id": "d1"}],
           "entries": [{"entry_id": "c1", "domain": "ping", "title": "192.168.4.50"}], "areas": [], "states": []}
    d = ha_devices(raw, ledger)[0]
    assert d.entities[0]["former"] == ["sensor.old_temp"]
    assert d.ips == ("192.168.4.50",) and d.macs == ("aa:bb",)
    g = resolve(MODEL, [d], [])
    assert set(things_by_label(g)["Office"]["entity_ids"]) == {"sensor.old_temp", "sensor.new_temp"}
    body = "\n".join(lines(g, ts=1))
    assert "er_member,thing=d:d1,source=ha_entity,key=sensor.old_temp label=\"sensor.old_temp\",current=false,display=\"Office · sensor.new_temp\" 1" in body


def test_suggestions_find_same_ip_and_guest_names_and_respect_rejections():
    a = dev("a", "Ping 192.168.4.214", "ping", ips=("192.168.4.214",))
    b = dev("b", "UGREEN NAS", "glances", ips=("192.168.4.214",))
    g = resolve(MODEL, [a, b], [Guest("influx", "lxc", "110"), Guest("pve", "node")])
    devs = {d.ref: d for d in (a, b)}
    s = suggest(g["things"] + [{"id": "d:x", "label": "InfluxDB", "kind": "device", "members": [{"source": "ha_device", "key": "x", "name": "InfluxDB"}]}], devs, MODEL)
    pairs = {frozenset((x["a"], x["b"])) for x in s}
    assert frozenset(("ha:a", "ha:b")) in pairs                      # same IP
    assert frozenset(("proxmox:influx", "ha:x")) in pairs           # "influx" inside "InfluxDB"
    s2 = suggest(g["things"], devs, dict(MODEL, not_aliases=[["ha:a", "ha:b"]]))
    assert not any(frozenset((x["a"], x["b"])) == frozenset(("ha:a", "ha:b")) for x in s2)


def test_a_chosen_label_names_the_thing_and_survives_regrouping():
    m = dict(MODEL, overrides={"ha:k2": {"name": "Kitchen thermostat", "kind": "hub"}})
    g = resolve(m, [dev("k1", "Kitchen", "ecobee", created=1), dev("k2", "Kitchen", "hue", created=2)], [])
    t = [x for x in g["things"] if any(mm["key"] == "k1" for mm in x["members"])][0]
    assert t["label"] == "Kitchen thermostat" and t["id"] == "d:k1" and t["kind"] == "hub"


def test_storage_pools_belong_to_their_disk_and_dont_run_on_anything():
    m = dict(MODEL, things=MODEL["things"] + [{"id": "box", "label": "Box", "members": ["proxmox:local"]}])
    g = resolve(m, [], [Guest("pve", "node"), Guest("local", "storage")])
    box = things_by_label(g)["Box"]
    assert box["storages"] == ["local"] and box["pve"] == ""
    assert not any(e["s"] == "box" and e["conn"] == "runs on" for e in g["edges"])


def test_the_same_name_picked_in_the_ui_joins_things_unless_kept_apart():
    m = dict(MODEL, overrides={"ha:c1": {"name": "Garage Camera"}, "ha:c2": {"name": "Garage Camera"}})
    devs = [dev("c1", "Garage", "eufy_event_gateway", created=1), dev("c2", "Garage Camera:21065", "homekit", created=2)]
    g = resolve(m, devs, [])
    cams = [t for t in g["things"] if t["label"] == "Garage Camera"]
    assert len(cams) == 1 and {x["key"] for x in cams[0]["members"]} == {"c1", "c2"}
    g2 = resolve(dict(m, not_aliases=[["ha:c1", "ha:c2"]]), devs, [])
    assert sum(1 for t in g2["things"] if t["label"] == "Garage Camera") == 2


def test_homekit_entries_join_by_name_without_their_port_and_add_no_links():
    m = dict(MODEL, observers=["ping", "homekit"])
    g = resolve(m, [dev("e1", "Front Yard", "eufy_event_gateway", created=1, via="hb"), dev("hb", "Homebase", "eufy_event_gateway", created=0),
                    dev("k1", "Front Yard:21068", "homekit", created=2)], [])
    cam = [t for t in g["things"] if any(x["key"] == "e1" for x in t["members"])][0]
    assert {x["key"] for x in cam["members"]} == {"e1", "k1"}
    assert [e["conn"] for e in g["edges"] if e["s"] == cam["id"]] == ["radio"]


def test_a_connection_set_for_an_observer_device_still_counts():
    m = dict(MODEL, observers=["homekit"], devices={"ha:b1": ["ha", "runs on"]})
    g = resolve(m, [dev("b1", "HA Bridge:21064", "homekit")], [])
    assert any(e["s"] == "d:b1" and e["t"] == "ha" and e["conn"] == "runs on" for e in g["edges"])


def test_entities_on_no_device_attach_to_a_thing_and_hidden_integrations_vanish():
    m = dict(MODEL, entities={"binary_sensor.coconut_barometer_public": "switch"}, hide_integrations=["marketplace"])
    loose = [{"entity_id": "binary_sensor.coconut_barometer_public", "name": "Coconut Barometer public", "state": "on"}]
    g = resolve(m, [dev("m1", "eero", "marketplace")], [], None, loose)
    sw = things_by_label(g)["Switch"]
    assert "binary_sensor.coconut_barometer_public" in sw["entity_ids"] and sw["entity_list"][0]["device"] == ""
    assert "eero" not in things_by_label(g)


def test_a_topology_box_follows_its_thing_and_is_published():
    m = dict(MODEL, topology={"nuc": {"x": 54, "y": 4, "w": 11, "h": 8, "status": "status_proxmox"}})
    g = resolve(m, [], [Guest("pve", "node")])
    assert things_by_label(g)["NUC · Proxmox"]["topo"]["status"] == "status_proxmox"
    body = "\n".join(lines(g, ts=1))
    assert 'topo_x=54.0' in body and 'topo_status="status_proxmox"' in body


def test_display_name():
    from lattice.resolve import display_name
    assert display_name("Tempest", "Temperature") == "Tempest · Temperature"
    assert display_name("Front Door Lock", "Front Door Lock") == "Front Door Lock"
    assert display_name("Front Door", "Front Door battery") == "Front Door · Battery"
    assert display_name("HVAC · Upstairs", "") == "HVAC · Upstairs"
    assert display_name("HVAC · Upstairs", "HVAC Upstairs cooling") == "HVAC · Upstairs · Cooling"
    assert display_name("Home Assistant - Home", "Home Assistant down") == "Home Assistant - Home · Down"
    assert display_name("eero Pro 6 Office", "Eero Office") == "eero Pro 6 Office"
    assert display_name("Downstairs Thermostat", "Downstairs") == "Downstairs Thermostat"
    assert display_name("Front Door Sensor", "Front Door") == "Front Door Sensor"
    assert display_name("Backyard Camera", "Backyard Motion") == "Backyard Camera · Motion"
    from lattice.resolve import short_name
    assert display_name("Proxmox", short_name("NUC Proxmox", "NUC · Proxmox")) == "Proxmox"
    assert display_name("Proxmox", short_name("NUC Proxmox round trip", "NUC · Proxmox")) == "Proxmox · Round trip"
    assert short_name("NUC · Proxmox Client", "NUC · Proxmox") == "Client"
    assert short_name("NUC · Proxmox NUC Proxmox", "NUC · Proxmox") == ""
    assert short_name("NUC · Proxmox NUC Proxmox round trip", "NUC · Proxmox") == "Round trip"
    assert short_name("Kitchen Temperature", "Kitchen Sensor") == "Kitchen Temperature"


def test_not_aliases_by_thing_id_or_name_keep_a_same_name_device_out():
    m = dict(MODEL, things=MODEL["things"] + [{"id": "hvac", "label": "HVAC"}], not_aliases=[["hvac", "@HVAC"]])
    g = resolve(m, [dev("t1", "HVAC", "ecobee")], [])
    assert sum(1 for t in g["things"] if t["label"] == "HVAC") == 2
    m = dict(MODEL, not_aliases=[["@Lamp 1", "ha:l2"]], overrides={"ha:l2": {"name": "Lamp 1"}})
    g = resolve(m, [dev("l1", "Lamp 1", "hue"), dev("l2", "Lamp 2", "hue")], [])
    assert sum(1 for t in g["things"] if t["label"] == "Lamp 1") == 2


def test_names_that_name_one_device_are_pinned_to_its_id():
    from lattice import model as model_mod
    m = {"things": [{"id": "ha", "label": "HA", "members": ["@Core"]}],
         "links": [["@Router", "@Core", "ethernet"]],
         "devices": {"@Ups": [None, None], "ha:u1": ["@Router", "usb"], "@Twin": ["@Router", "wi-fi"]},
         "not_aliases": [["@Lamp 1", "@Lamp 2"]], "topology": {"@Router": {"x": 1.0, "y": 1.0, "w": 1.0, "h": 1.0}}}
    devs = [dev("c1", "Core"), dev("r1", "Router"), dev("u1", "UPS"), dev("l1", "Lamp 1"), dev("l2", "Lamp 2"),
            dev("w1", "Twin"), dev("w2", "Twin")]
    pins = resolve(m, devs, [])["pins"]
    assert "@Twin" not in pins                    # a name rule for two devices stays a name
    assert model_mod.pin(m, pins)
    assert m["things"][0]["members"] == ["ha:c1"]
    assert m["links"] == [["ha:r1", "ha:c1", "ethernet"]]
    assert m["devices"] == {"ha:u1": [None, None], "@Twin": ["ha:r1", "wi-fi"]}   # the rule the resolver used stays
    assert m["not_aliases"] == [["ha:l1", "ha:l2"]]
    assert list(m["topology"]) == ["ha:r1"]
    assert not model_mod.pin(m, resolve(m, devs, [])["pins"])


def test_a_join_made_by_name_is_written_in_by_id_and_survives_renames():
    from lattice import model as model_mod
    m = {"things": [{"id": "nuc", "label": "NUC", "members": ["proxmox:local"]}]}
    devs = [dev("g1", "NUC", "glances"), dev("p1", "Mac mini", "ping"), dev("m1", "Mac mini", "mac")]
    g = resolve(m, devs, [Guest("local", "storage")])
    assert model_mod.pin(m, g["pins"], g["adopt"])
    assert m["things"][0]["members"] == ["proxmox:local", "ha:g1"]
    assert [sorted(p) for p in m["aliases"]] == [["ha:m1", "ha:p1"]]
    m["things"][0]["label"] = "NUC 15"                     # renamed here
    devs = [dev("g1", "NUC 7 Glances", "glances"), dev("p1", "Mac mini", "ping"), dev("m1", "Mac Studio", "mac")]   # and in HA
    g = resolve(m, devs, [Guest("local", "storage")])
    t = things_by_label(g)
    assert {x["key"] for x in t["NUC 15"]["members"]} == {"g1", "local"}
    mac = [t for t in g["things"] if any(x["key"] == "p1" for x in t["members"])][0]
    assert {x["key"] for x in mac["members"]} == {"p1", "m1"}
    assert not model_mod.pin(m, g["pins"], g["adopt"])    # nothing new to write


def test_split_still_undoes_a_join_made_by_name():
    from lattice import model as model_mod
    m = {"things": [], "not_aliases": [["ha:k1", "ha:k2"]]}
    g = resolve(m, [dev("k1", "Kitchen", "ecobee"), dev("k2", "Kitchen", "hue")], [])
    assert g["adopt"] == {"members": {}, "aliases": []}
    assert not model_mod.pin(m, g["pins"], g["adopt"])


# ---------------------------------------------------------------- two houses: Home and Cabin
TWO = {
    "sites": {"home": {"label": "Home", "ha": "ha"}, "cabin": {"label": "Cabin", "ha": "cabin"}},
    "things": [{"id": "ha", "label": "Home Assistant - Home", "members": ["proxmox:homeassistant"]},
               {"id": "cabin", "label": "Home Assistant - Cabin", "site": "cabin", "members": ["proxmox:cabin:homeassistant"]},
               {"id": "eero", "label": "eero Home"},
               {"id": "cabin_eero", "label": "eero Pro", "site": "cabin"},
               {"id": "ts", "label": "Tailscale", "site": "shared"}],
    "integrations": {"ecobee": ["eero", "wi-fi"], "tailscale": ["ts", "tailnet"]},
    "services": {"parent": "ha", "conn": "service", "runs_on": ["hassio"]},
}


def hdev(id, name, integration="x", **kw):
    return Device(id=id, name=name, integration=integration, site="cabin", **kw)


def test_cabin_refs_carry_the_house_and_home_refs_stay_as_they_were():
    assert dev("a", "A").ref == "ha:a" and hdev("a", "A").ref == "ha:cabin:a"
    assert Guest("pve", "node").ref == "proxmox:pve" and Guest("pve", "node", site="cabin").ref == "proxmox:cabin:pve"
    g = resolve(TWO, [dev("l1", "Thermostat", "ecobee"), hdev("h1", "Thermostat", "ecobee")], [])
    ids = {t["id"]: t for t in g["things"]}
    assert ids["d:l1"]["site"] == "home" and ids["d:cabin:h1"]["site"] == "cabin"
    assert ids["d:cabin:h1"]["members"][0]["ref"] == "ha:cabin:h1"
    assert ids["ts"]["site"] == "shared" and ids["eero"]["site"] == "home"


def test_the_same_name_in_two_houses_is_two_things():
    g = resolve(TWO, [dev("l1", "Apple TV", "apple_tv"), hdev("h1", "Apple TV", "apple_tv")], [])
    assert sum(1 for t in g["things"] if t["label"] == "Apple TV") == 2
    assert g["adopt"]["aliases"] == []
    # nor does a model thing take the other house's namesake
    g = resolve(TWO, [hdev("h2", "eero Home", "eero")], [])
    assert not [t for t in g["things"] if t["id"] == "eero"][0]["members"]


def test_a_rule_for_homes_gear_leaves_cabins_devices_alone():
    g = resolve(TWO, [dev("l1", "Home ecobee", "ecobee"), hdev("h1", "Cabin ecobee", "ecobee"), hdev("t1", "cabin-pve", "tailscale")], [])
    edges = {(e["s"], e["t"], e["conn"]) for e in g["edges"]}
    assert ("d:l1", "eero", "wi-fi") in edges
    assert ("d:cabin:h1", "cabin", "integration") in edges          # Cabin's HA, not Home's eero
    assert ("d:cabin:t1", "ts", "tailnet") in edges                 # a shared parent applies in both houses
    # a rule written for Cabin only
    m = dict(TWO, integrations={**TWO["integrations"], "cabin:ecobee": ["cabin_eero", "wi-fi"]})
    edges = {(e["s"], e["t"], e["conn"]) for e in resolve(m, [hdev("h1", "Cabin ecobee", "ecobee")], [])["edges"]}
    assert ("d:cabin:h1", "cabin_eero", "wi-fi") in edges


def test_each_houses_services_hang_off_its_own_ha_and_guests_off_its_own_node():
    devs = [dev("s1", "Supervisor", "hassio", entry_type="service"), hdev("s2", "Supervisor", "hassio", entry_type="service")]
    guests = [Guest("pve", "node"), Guest("homeassistant", "qemu", "100"),
              Guest("cabin-pve", "node", site="cabin"), Guest("homeassistant", "qemu", "100", site="cabin"), Guest("local", "storage", site="cabin")]
    g = resolve(TWO, devs, guests)
    edges = {(e["s"], e["t"], e["conn"]) for e in g["edges"]}
    assert ("d:s1", "ha", "runs on") in edges and ("d:cabin:s2", "cabin", "runs on") in edges
    assert ("ha", "pve:pve", "runs on") in edges and ("cabin", "pve:cabin:cabin-pve", "runs on") in edges
    assert things_by_label(g)["Home Assistant - Cabin"]["pve"] == "homeassistant"
    assert things_by_label(g)["Home Assistant - Cabin"]["site"] == "cabin"
    assert {t["id"] for t in g["things"]} >= {"pve:cabin:local", "pve:cabin:cabin-pve"}


def test_name_refs_pin_to_their_house():
    from lattice import model as model_mod
    m = dict(TWO, links=[["@cabin:Office Beacon", "cabin_eero", "wi-fi mesh"], ["@Office Beacon", "eero", "wi-fi mesh"]])
    devs = [dev("l1", "Office Beacon", "eero"), hdev("h1", "Office Beacon", "eero")]
    g = resolve(m, devs, [])
    edges = {(e["s"], e["t"], e["conn"]) for e in g["edges"]}
    assert ("d:cabin:h1", "cabin_eero", "wi-fi mesh") in edges and ("d:l1", "eero", "wi-fi mesh") in edges
    assert g["pins"] == {"@cabin:Office Beacon": "ha:cabin:h1", "@Office Beacon": "ha:l1"}
    assert model_mod.pin(m, g["pins"])
    assert m["links"][:2] == [["ha:cabin:h1", "cabin_eero", "wi-fi mesh"], ["ha:l1", "eero", "wi-fi mesh"]]
    assert not model_mod.validate(m)


def test_suggestions_never_pair_two_houses_and_publish_says_the_house():
    a = dev("a", "HomePod", "homekit", ips=("192.168.4.50",))
    b = hdev("b", "HomePod", "homekit", ips=("192.168.4.50",))     # same name and address, other house
    c = dev("c", "Bedroom speaker", "sonos", ips=("192.168.4.50",))
    g = resolve({}, [a, b, c], [])
    s = suggest(g["things"], {d.ref: d for d in (a, b, c)}, {})
    pairs = {frozenset((x["a"], x["b"])) for x in s}
    assert frozenset(("ha:a", "ha:c")) in pairs and not any("ha:cabin:b" in p for p in pairs)
    body = "\n".join(lines(g, ts=1))
    assert 'er_node,thing=d:cabin:b ' in body and 'site="cabin"' in body and 'site="home"' in body


def test_cabins_loose_entities_are_named_with_the_house():
    from lattice.sources import loose_entities
    raw = {"entities": [], "states": [{"entity_id": "sensor.wan", "attributes": {"friendly_name": "WAN"}, "state": "up"}]}
    e = loose_entities(raw, "cabin")[0]
    assert e["key"] == "cabin:sensor.wan" and e["entity_id"] == "sensor.wan"
    m = dict(TWO, entities={"cabin:sensor.wan": "cabin_eero"})
    t = things_by_label(resolve(m, [], [], loose=[e]))["eero Pro"]
    assert t["entity_ids"] == ["cabin:sensor.wan"]


def test_a_cabin_entity_never_takes_a_home_entitys_name():
    # both houses have a sensor.ping_internet_rtt, on one shared thing; publish keys Cabin's by house
    a = dev("a", "1.1.1.1", "ping", entities=[{"entity_id": "sensor.ping_internet_rtt", "name": "Home RTT"}])
    b = hdev("b", "1.1.1.1", "ping", entities=[{"entity_id": "sensor.ping_internet_rtt", "name": "Cabin RTT"}])
    m = dict(TWO, aliases=[["ha:a", "internet"], ["ha:cabin:b", "internet"]],
             things=TWO["things"] + [{"id": "internet", "label": "Internet", "site": "shared"}])
    t = things_by_label(resolve(m, [a, b], []))["Internet"]
    assert t["entity_ids"] == ["cabin:sensor.ping_internet_rtt", "sensor.ping_internet_rtt"]
    body = "\n".join(lines(resolve(m, [a, b], []), ts=1))
    assert 'source=ha_entity,key=sensor.ping_internet_rtt label="Home RTT"' in body
    assert 'source=ha_entity,key=cabin:sensor.ping_internet_rtt label="Cabin RTT"' in body


def test_validate_knows_sites():  # "garage" is not a configured site
    from lattice import model as model_mod
    assert not model_mod.validate(TWO)
    assert model_mod.validate(dict(TWO, things=[{"id": "x", "label": "X", "site": "garage"}]))
    assert model_mod.validate(dict(TWO, sites={"garage": {}}))


def test_floors_follow_each_house_own_areas_and_are_published():
    raw = {"floors": [{"floor_id": "up", "name": "Upstairs", "level": 1}, {"floor_id": "down", "name": "Downstairs", "level": 0}],
           "areas": [{"area_id": "bed", "name": "Bedroom", "floor_id": "up"}, {"area_id": "kit", "name": "Kitchen", "floor_id": "down"},
                     {"area_id": "yard", "name": "Back Yard", "floor_id": None}],
           "devices": [{"id": "s1", "name": "Bed sensor", "area_id": "bed"}, {"id": "y1", "name": "Hose", "area_id": "yard"}]}
    from lattice.sources import floors_by_area
    fl = floors_by_area(raw)
    assert fl == {"Bedroom": {"name": "Upstairs", "level": 1}, "Kitchen": {"name": "Downstairs", "level": 0}}
    devs = ha_devices(raw, {}) + [hdev("h1", "Gym sensor", area="Bedroom")]
    assert devs[0].floor == "Upstairs" and devs[1].floor == ""
    # a house's floors don't apply to the other's same-named area; an area set in the UI gets its floor
    m = dict(TWO, overrides={"ha:y1": {"area": "Kitchen"}})
    g = resolve(m, devs, [], floors={"home": fl})
    ids = {t["id"]: t for t in g["things"]}
    assert (ids["d:s1"]["floor"], ids["d:s1"]["floor_level"]) == ("Upstairs", 1)
    assert ids["d:y1"]["floor"] == "Downstairs" and ids["d:cabin:h1"]["floor"] == ""
    assert ids["d:s1"]["members"][0]["floor"] == "Upstairs"
    rows = lines(g, ts=1)
    node = next(r for r in rows if r.startswith("er_node,thing=d:s1 "))
    assert 'floor="Upstairs"' in node and "floor_level=1i" in node
    assert "floor_level" not in next(r for r in rows if r.startswith("er_node,thing=d:cabin:h1 "))
