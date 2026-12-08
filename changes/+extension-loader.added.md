The server reads the descriptor `table_extension` of every installed Django app, checks its
`api` range against the new `api.API_VERSION` ("1.0.0") and its `protocol` list against the
table protocol, and mounts the URLs of each active extension at `x/<id>/`. The table's `state`
lists the extensions enabled for its game in `extensions`. The dashboard of the management
screens shows the server API's version and every extension with its status, and why an extension
is incompatible or failed.
