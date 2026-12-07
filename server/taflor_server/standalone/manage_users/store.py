"""The Security screen's store on a standalone instance (``manage.security.store``):
the instance settings (``InstanceSetting``), where env and ``taflor.toml`` lock
a key (SPEC §2.1). The install policy reads them through
``operator.plugin_policy``, so a saved value counts at the next use."""

from taflor_server.standalone.models import InstanceSetting, instance_setting_lock


class InstanceSettingsStore:
    def lock(self, key):
        return instance_setting_lock(key)

    def save(self, key, value):
        if self.lock(key):
            raise PermissionError(f"{key} is set by the operator.")
        InstanceSetting.objects.update_or_create(key=key, defaults={"value": value})
