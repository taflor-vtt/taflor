class NoTableModels:
    """No tables for the server app's models (app label ``table``): the service imports them
    for the validator only. Without this, the test database would create them, and some need
    PostgreSQL."""

    def allow_migrate(self, db, app_label, **hints):
        return False if app_label == "table" else None
