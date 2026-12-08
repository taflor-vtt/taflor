# @taflor/protocol

The protocol package of Taflor (SPEC §3.1, §6.10): the JSON Schemas of the websocket protocol, the
plugin manifest, the server extension descriptor, the sheet protocol and the table page's config,
the capability catalogue, and the conformance scenarios. It is the single source of these schemas:
server validation, the client's types and the conformance suite are generated from it or checked
against it.

Published on PyPI as `taflor-protocol` (Python package `taflor_protocol`), MPL-2.0, since 0.4.1.
The JavaScript package `@taflor/protocol` is private from 0.8.0 on: npm keeps the versions
published before, and no new ones follow. The schemas are served at their `$id`,
`https://taflor.org/schemas/<path>`, for editors and validators.

## Contents

| path | what |
|---|---|
| `schemas/protocol/v3/` | protocol version 3 (SPEC §6): `envelope`, `error`, `state`, `object`, one schema per message in `client/` and `server/`, the dispatchers `client-message.json` and `server-message.json`, shared `common.json`, and the schema of the capability catalogue |
| `schemas/manifest/v2.json` | the plugin manifest `table-plugin.json`, `manifestVersion` 2 (SPEC §7.3) |
| `schemas/extension/v1.json` | the server extension descriptor (SPEC §9.2) |
| `schemas/content/v1/<registry>.json` | the data files of the seven registries that take one (`markerStyles`, `notePapers`, `noteFonts`, `noteInks`, `clothPatterns`, `trails`, `skins`), which an install checks (SPEC §7.6, §10.2) |
| `schemas/sheet/v1/message.json` | the sheet and panel protocol v1, postMessage (SPEC §7.14) |
| `schemas/page-config/v1.json` | the table page's configuration `#table-config`, which the client builds its `ClientHost` from (SPEC §3.5, §5.8) |
| `schemas/conformance/v3/scenario.json` | the conformance scenario format (SPEC §13.2) |
| `schemas/common/v1.json` | ids, versions and paths shared by all of them |
| `data/capabilities.json` | the capability catalogue (SPEC §6.4) |
| `data/permissions.json`, `schemas/manifest/permissions/v1.json` | the permission catalogue of plugin manifests and its schema (SPEC §7.3) |
| `data/hooks.json`, `schemas/manifest/hooks/v1.json` | the catalogue of client hooks (`ctx.hooks`) and its schema: role, payload schema, async, per frame, since, `called: false` while the core has no call site (SPEC §7.10.2) |
| `data/server-hooks.json`, `schemas/hooks/server/v1.json` | the catalogue of server hooks, the Django signals of `api.hooks`: their arguments, sender, async, cancels, since (SPEC §9.3) |
| `conformance/FORMAT.md`, `conformance/v3/<capability>/*.yaml` | the scenario format and the scenarios |
| `conformance.js` (Node) | the JavaScript conformance runner: `loadScenarios()`, `runScenario(scenario, target)` with the matcher of `FORMAT.md`, `serverMessageValidator()`; it needs the dev dependencies `yaml` and `ajv` (SPEC §13.2) |

Every schema is JSON Schema draft 2020-12. Its `$id` is `https://taflor.org/schemas/` plus its path
in `schemas/`, and the folder carries the version (`protocol/v3/`, `manifest/v2.json`). A schema
references others by absolute `$id`, so load all of them into your validator first.

The wire protocol, the plugin manifest and the conformance scenario format get a new version when
they change. The package carries only the current one of each. Older ones stay in the releases
that had them: protocol 2 and `manifestVersion` 1 in 0.4.x. The page configuration, which only a
release's own server and client exchange, and the shared defs in `common/v1.json` change with the
release and keep their version. Run the server and the client of the same release.

The sheet protocol has its own version in its handshake (SPEC §7.14), because sheet pages can come
from another site. Its v1 messages keep their shape. A roll result it passes on is protocol 3's
`dice.rolled`, so a dice skin or effect in it is named `<plugin>:<name>`. An effect that is
switched off is the core's `none`.

## Versions

```python
from taflor_protocol import PROTOCOL_VERSION, API_VERSION  # 3, "1.0.0"
```

```js
import { PROTOCOL_VERSION, API_VERSION } from "@taflor/protocol";
```

`PROTOCOL_VERSION` is the wire protocol (SPEC §6.2), `API_VERSION` the plugin API (§3.7).

`version.js` holds these constants and imports nothing, so the browser client loads it as it is
(no build step); the package's `.` export resolves to it outside Node. `index.js`, the `.` export
in Node, re-exports them and adds the schema loaders, which need `node:fs`.

The package version is the product's: `scripts/version.py` keeps `package.json` and
`taflor_protocol.__version__` (which the wheel reads) equal to `VERSION` in the repository root.

## Validating

Python (needs `jsonschema`: install `taflor-protocol[validate]`):

```python
from taflor_protocol import validator

validator("protocol/v3/client-message.json").validate(
    {"type": "ping", "x": 10, "y": 20}
)
```

Node, with any 2020-12 validator, e.g. ajv:

```js
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import { loadSchemas, BASE_URI } from "@taflor/protocol";

const ajv = new Ajv2020({ strictTypes: false });
addFormats(ajv);
ajv.addKeyword({ keyword: "x-taflor-open", schemaType: "string" });
for (const schema of loadSchemas().values()) ajv.addSchema(schema);
const check = ajv.getSchema(BASE_URI + "protocol/v3/client-message.json");
```

## Conformance scenarios

`taflor_protocol.scenarios()` returns the scenarios of a protocol version as `(path, scenario)`
pairs, for a runner (SPEC §13.2, `conformance/FORMAT.md`). It reads YAML: install
`taflor-protocol[scenarios]` (PyYAML).

## Rules the schemas follow

- **Extra fields.** Messages accept fields they don't define, in both directions: adding an
  optional field does not raise `PROTOCOL_VERSION` (SPEC §6.2), so an older reader must not refuse
  it. Patches (`object.update`, `object.preview`, `table.update`) refuse unknown keys. The manifest and the extension descriptor refuse unknown fields too; extras go only in top-level `x-<name>` fields (SPEC §3.7).
- **Ids.** A registry entry or an object kind that a plugin owns is `<plugin>:<name>` on the wire
  and in storage (common `entryId` and `kindId`), for example `dice-skins:light` or
  `markers:marker`. A bare name is the core's: its kinds (`image`, `map`, `token`, `note`, `prop`),
  its own entries (`classic`, `ripple`, `arrow`, `label`) and the reserved values `none`, `own` and
  `image` (SPEC §3.6, §7.7). Most id fields are plain strings here, and the server checks them
  against the registries.
- **Namespaced messages** (`x.<id>.<name>`) pass the dispatchers with any payload. Their payload
  schema comes from the plugin manifest or the server extension (SPEC §6.6).
- **What a schema can't check** stays with the server or the install pipeline: who may send what,
  limits that depend on the object (a die's sides), data depth and size, file contents and the
  trust tier (SPEC §10.2, §10.4).
- **v1 limits.** Where SPEC names a message without its fields, the fields and limits come from
  protocol v1 (`server/taflor_server/protocol.py` and friends), since v3 keeps v1's message set
  (SPEC §6.6).
- **Open points.** Where SPEC is silent or ambiguous, or a part is a working draft, the schema says so in an `"x-taflor-open"` annotation instead of guessing quietly. Validators ignore it; ajv needs it
  registered as a keyword (see above).

## Tests

```sh
uv run python -m unittest discover -s tests   # jsonschema
npm ci && npm test                            # ajv
```

`scripts/check.sh` runs both as the unit `protocol`. Both check that every schema is valid 2020-12 and every `$ref` resolves, that each schema accepts
its valid fixtures (`tests/fixtures/*.json`) and refuses its invalid ones, that the dispatchers
list exactly the messages of SPEC §6.6, and that the conformance scenarios match their schema and
their `send` messages validate as client messages. `tests/conformance.test.js` checks the JavaScript runner. The client unit plays every
scenario with it against `OfflineSync` (`server/taflor_server/tests/js/test_conformance_offline.mjs`),
which lists the scenarios only a server can pass and why.
