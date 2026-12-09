A plugin's `requires` of type `server-extension` is checked: the extension has to be active on
the server, at a version in the range, and enabled for the game, so one that belongs to a plugin
needs that plugin on too. Before, such a requirement always counted as missing. The table page
no longer skips a plugin that requires a server extension, and an unknown message of an enabled
extension is refused as unregistered, not as disabled.
