Plugins install for real now (SPEC §10), through the services the management screens will share and through the command line:
- `taflor plugin install` takes a folder, a `.zip` file, `owner/repo[@tag]` from GitHub, a manifest URL or `catalog:<id>[@version]`. It shows the review (tier, permissions, CSP origins, modules, size, hash and whether it is verified) and asks before installing. A module (T3) plugin also needs `--trust-code`.
- `list`, `verify`, `update` (with `--game` or `--all-games` to move games to the new version, and `--confirm-growth` when it asks for more), `remove` (keeps the plugin's data unless `--delete-data`, which runs `taflor backup` first), `enable` and `disable` per game, and `link` for development (DEBUG only).
- `taflor safe-mode on|off|status` runs every table with the bundled plugins only.
- The instance keeps the two newest versions of each plugin and every version a game pins. Every action writes an audit row.
- `plugins.preinstalled` is installed from the configured catalogues when `taflor serve` starts. A preconfigured host runs `manage.py taflor_plugins_preinstall`.
