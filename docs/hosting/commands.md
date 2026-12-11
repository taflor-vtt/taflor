---
id: commands
summary: Every subcommand of the taflor command, in the container image and in the Python package.
kind: reference
since: 0.8.0
applies_to: pre-release
---

# The taflor command { #commands }

`taflor` is the command line tool of the standalone instance. In the container it runs as
`docker compose exec taflor taflor <command>`, and without Docker as `taflor <command>` with the
instance's settings in the environment ([Installing without Docker](without-docker.md)).
`taflor <command> --help` describes each command.

| command | what it does |
|---|---|
| `serve` | serves the instance. `--bind host:port` (default `127.0.0.1:8000`), `--workers N`, `--migrate` to apply the migrations first. On a new instance it follows the [unattended setup](unattended.md)'s variables. It runs hypercorn as a process of its own and starts it again when the management screens ask for a restart ([Restarting](extensions.md#restart)). The image runs it on start |
| `migrate` | applies the database migrations |
| `createadmin <name>` | creates an administrator account and asks for its password. `--password-stdin` reads it from the first line of the input instead, for scripts, and `--email` sets the e-mail address |
| `setup reset` | reopens the setup wizard with a new token ([The first start](first-start.md#reset)) |
| `setup status` | says whether setup is open or when it was completed |
| `setup apply` | runs the [unattended setup](unattended.md) of `TAFLOR_ADMIN_USERNAME` once, as `serve` does at every start |
| `doctor` | checks the database, the migrations, the data directory, the disk and Redis, and says how to fix what fails. It names the operator file and the mail server. `--send-test-mail <address>` sends a test mail |
| `backup` | writes a backup archive to `backups/` in the data directory. `--keep N` then deletes all but the N newest ([Backup and restore](backup.md)) |
| `game export <key>` | writes the game as `<key>.taflor.zip` ([Export a game](backup.md#export)) |
| `game import <file> --gm <user>` | makes a new game of an archive, led by `<user>` ([Import a game](backup.md#import)) |
| `plugin install <source>` | installs a plugin from a folder, a `.zip` file, `owner/repo[@tag]`, a manifest URL or a catalogue. `--game <key>` installs into one game |
| `plugin list` | lists the installed plugins |
| `plugin update <plugin>` | installs the newest version the plugin's source offers. `--game` or `--all-games` moves games to it |
| `plugin remove <plugin>` | uninstalls a plugin and keeps its data, unless `--delete-data` |
| `plugin verify` | checks the installed files against their hashes |
| `plugin enable <plugin> --game <key>`, `plugin disable …` | switches a plugin on or off in a game |
| `plugin recheck <plugin>` | checks the objects of the plugin in every game that uses it against the version the game uses, after you changed a version in `taflor.toml` ([Plugins](plugins.md#locked)). `--game <key>` checks one game |
| `plugin link <folder>` | links a plugin folder for development, only with `DEBUG` ([Extending Taflor](../extending/index.md)) |
| `extension install <source>` | installs a server extension from `registry:<id>[@<version>]` (the official registry), `pip:<package>==<version>`, `git+https://<host>/<path>@<tag>` or `path:/<folder>`. `--app <module>` names its Django app when the package doesn't. It loads at the next start ([Server extensions](extensions.md)) |
| `extension remove <app>` | backs up the database, drops the extension's tables and uninstalls it. `--keep-data` keeps its tables, `--no-backup` skips the backup, `--yes` the question |
| `extension list` | lists the server extensions with their source, version and state |
| `extension sync` | installs the extensions of `extensions.lock` and `taflor.toml` again when their environment is missing or was built for another Taflor or Python version. The image runs it before every start |
| `safe-mode on`, `off`, `status` | switches safe mode: every table loads only the bundled plugins ([Plugins](plugins.md)), and from the next start the server extensions of `extension install` stay out. It works while an extension stops the server from starting ([Server extensions](extensions.md#safe-mode)) |
| `manage <command>` | runs any Django management command |

Two Django commands that operators use:

```sh
docker compose exec taflor taflor manage changepassword <user>
docker compose exec taflor taflor manage taflor_audit_prune --days 90
```

The first sets a new password for an instance account. The second deletes the audit log's rows
older than the given number of days. `serve` does that with 365 days at every start.
