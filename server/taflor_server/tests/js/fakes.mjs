// Shared fakes for the node client tests. A helper module, not a test (test_js_clients.py skips it).
// They live in @taflor/testkit now (testkit/src/table.js); this shim keeps the tests' imports.
export { fakeCamera, fakeStore, fakeTable, inert, Table, TABLE_FIELDS } from "../../../../testkit/src/table.js";
export { fakeHost } from "../../../../testkit/src/host.js";
