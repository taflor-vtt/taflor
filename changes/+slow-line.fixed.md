One person's slow or dead connection no longer holds up everybody else on the server. Until now all
tables stood still while the server waited for that person to read, and sometimes until it was
restarted. Now only a connection that falls more than 8 MiB or 10,000 messages behind is closed, and
its table connects again. If more than 64 MiB wait for all connections together, 1 MiB is enough for that.
