# Vendored libraries of the management UI

The management UI (`taflor_server.manage`) has no build step (SPEC §11.2). It loads htmx as one
static file, unmodified from the npm package.

| file | package | source file in the package | licence | sha256 |
|---|---|---|---|---|
| `htmx-2.0.11.min.js` | [htmx.org](https://www.npmjs.com/package/htmx.org) 2.0.11 | `dist/htmx.min.js` | 0BSD, `LICENSE-htmx.txt` | `d6fdc75f204e6bdefa99b69bf1e6d4ac69b8a364f77929f45c13476b4000f717` |

To update it, run `npm pack htmx.org@<version>`, copy `dist/htmx.min.js` under the new versioned
name and its `LICENSE`, change the path in `templates/taflor_manage/base.html` and this table.
The pages turn off what the strict policy forbids anyway (`eval`, inline indicator styles) in
the `htmx-config` meta tag of that template.
