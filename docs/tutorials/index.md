# Getting started

Lattice is one Python service with an SQLite file for its data. Start it, push some records, open the page.

```mermaid
flowchart LR
  C[config.yaml<br/>optional] --> L[lattice]
  T[LATTICE_TOKEN<br/>optional] --> L
  L --> D[(data_dir<br/>lattice.db)]
  L --> U[UI and API on :8095]
```

## First run in five minutes

1. Install and start it:

    ```bash
    pip install "git+https://github.com/areed145/lattice"
    LATTICE_DATA_DIR=./data lattice serve
    ```

2. Push two records from two sources that share a serial number:

    ```bash
    curl -X POST localhost:8095/api/ns/demo/records -H 'Content-Type: application/json' -d '{
      "source": "erp", "records": [
        {"key": "EQ-1", "kind": "pump", "name": "Export pump", "identifiers": {"serial": "SN40123"},
         "attributes": {"manufacturer": "Sulzer"}}]}'
    curl -X POST localhost:8095/api/ns/demo/records -H 'Content-Type: application/json' -d '{
      "source": "cmms", "records": [
        {"key": "A/77", "kind": "pump", "identifiers": {"serial": "SN40123"}, "attributes": {"rating_kw": 250}}]}'
    ```

3. Ask which entity the second record is:

    ```bash
    curl 'localhost:8095/api/ns/demo/lookup?ref=cmms:A/77'
    curl 'localhost:8095/api/ns/demo/entities?q=export'
    ```

    One entity, with both records, the name from `erp` and both attributes.

4. Open `http://localhost:8095/web`. The **demo** namespace has one entity; its page shows both records. Or, in
   another terminal, run `lattice` for the keyboard [console](../reference/console.md), which `http://localhost:8095`
   also opens: `3` lists the entities.

5. For a fuller picture, load the example `crm` and `plant` namespaces:

    ```bash
    python examples/demo.py http://localhost:8095
    ```

The namespace was made by the first write, with an empty ontology: every identifier scheme matches exactly. Write
an [ontology](../explanation/ontology.md) to say otherwise.

## Next

| Page | What's in it |
|---|---|
| [Install](../how-to/install.md) | pip and systemd, Docker, upgrading, and a development setup |
| [Configuration](../reference/configuration.md) | The config file and every key |
| [The console](../reference/console.md) | `lattice` with no command: every tab and key |
| [How it works](../explanation/index.md) | Records, resolution, stable ids, golden values, relations and review |
| [The ontology](../explanation/ontology.md) | Kinds, relation types, identifier schemes and source priority |
| [Writing a client](../how-to/clients/index.md) | How a connector feeds Lattice, with the clients that use it |
| [HTTP API](../reference/api.md) | Every route, and the Python client |
