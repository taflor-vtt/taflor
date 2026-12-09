An empty token picker, library or prop picker now says how to fill it, with links that open in a
new tab: on the standalone server to the game's characters, its settings and, for admins, the
plugins and the 3D objects. Hosts give these hints through `TableHost.empty_hints()` (server API
1.1.0), and the page config carries them as `host.hints`.
