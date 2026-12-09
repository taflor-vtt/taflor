Two optional host methods (server API 1.1.0): `TableHost.new_game_url()` names the host's own *New
game* page, which the management screen *Games* then links instead of its own form, and
`TableHost.game_url()` names the host's page of a game, which the game's management screen links as
the way back. Both default to None, which keeps the screens as they were.
