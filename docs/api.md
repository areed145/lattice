# HTTP API

| Method and path | Returns |
|---|---|
| `GET /` | The UI. |
| `GET /healthz` | `ok`. |
| `GET /api/graph` | `{things, edges, generated}`: the resolved graph, for anything that wants it. |
| `GET /api/state` | Everything the UI shows: the public config, source status, things, edges, suggestions, issues and the model. |
| `GET /api/model.yaml` | The live model as YAML. |
| `POST /api/action` | An edit. Returns the new state. |

## Deep links

The UI's tabs are `#map`, `#suggestions`, `#things`, `#things/<id>`, `#issues` and `#model`. `#find/<name>` opens
the thing with that name (or a member with it), which is how a dashboard links to "edit this in Lattice". A Grafana
multi-value variable's `{A,B}` form opens the first that matches.

## Edits

Lattice has no login, so it only takes changes from its own page: a `POST` must carry `X-Lattice: 1`. Another site's
page can't send that header without a CORS preflight, which Lattice never answers. Pages are also served with
`X-Frame-Options: DENY` and a same-origin content security policy.

The body is JSON with an `action`:

| action | Fields | Does |
|---|---|---|
| `alias` | `a`, `b` | One thing. |
| `not_alias` | `a`, `b` | Never one thing (also splits a same-name pair). |
| `unreject` | `a`, `b` | Forget a "Different". |
| `link` | `a`, `b`, `conn` | `a` connects up to `b`. For an HA device this replaces how it connects. |
| `unlink` | `a`, `b`, `conn` | Remove a connection set in the model. |
| `thing` | `thing: {id, label, area, kind, site, members}` | Add or change a model thing. |
| `delete_thing` | `a` | Remove a model thing. |
| `edit` | `thing`, `name`, `kind`, `area`, `site` | What a thing is called and is. Blank means what HA says. |
| `quiet`, `unquiet` | `device` | An HA device with no connection of its own. |
| `observers` | `list` | Set the observer integrations. |
| `attach`, `detach` | `thing`, `entity` | Attach an entity on no device to a thing. |
| `hide_integration` | `integration` | Not things at all. |
| `topo` | `thing`, `box: {x, y, w, h, status}` or `null` | Its box on a topology diagram. |
| `refresh` | | Read the sources now. |

```bash
curl -X POST http://lattice:8095/api/action -H 'X-Lattice: 1' -H 'Content-Type: application/json' \
  -d '{"action": "alias", "a": "d:abc123", "b": "nuc"}'
```
