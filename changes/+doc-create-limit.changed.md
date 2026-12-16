The server takes at most 10 `doc.create` a second on one socket and refuses more with `rate.limited`.
Creating documents over HTTP and importing a game aren't affected.
