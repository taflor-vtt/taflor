"""The Redis cache of a test process (``runner.process_model_settings``)."""

from django.core.cache.backends.redis import RedisCache


class ProcessRedisCache(RedisCache):
    """Django's Redis cache whose ``clear()`` removes this process's keys only.

    ``RedisCache.clear()`` empties the whole Redis database (FLUSHDB). The test processes of a
    run share one, each under its own ``KEY_PREFIX``, and every test clears the cache
    (``FakeHost.reset``): one process would wipe the keys of the tests the others are running.
    """

    def clear(self):
        client = self._cache.get_client(None, write=True)
        keys = list(client.scan_iter(match=f"{self.key_prefix}:*", count=1000))
        if keys:
            client.delete(*keys)
        return True
