Plugins and server extensions talk through namespaced messages `x.<id>.<name>`. A plugin sends
its own with `ctx.messages.send` and hears them with `ctx.messages.on`. A `relay` goes to everyone
at the table, the game masters or the others, and a server extension registers `command`
messages with a handler in `api.registry.messages`. The server checks that the plugin is
enabled, the message declared, the role allowed, the rate kept and the payload valid, and answers
a message with a request with `message.done`. `query` messages come with 1.x and are refused
until then.
