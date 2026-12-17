`doc.subscribed` comes in pages of at most 256 KiB instead of 4 MiB, so one long list no longer blocks a
slow line. Clients that follow the `cursor` need no change, and these further pages have a limit of
their own, 160 a second. Reload a table that was open during the update: until then its "Characters" list
may lack some of more than 1 MiB of characters.
