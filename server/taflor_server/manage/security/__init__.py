"""The Security screen of the management UI (SPEC §11.1): the install policy's
sources and tiers, the catalogues, the plugins' CSP additions, the frames
origin and safe mode, read through ``installs.policy.policy()``.

The core doesn't know where a host keeps these values. ``store`` names where
the screen may write and which keys are locked: by default every key is locked
(``TABLE_PLUGINS`` in the host's settings), and the standalone host registers
a store over its instance settings, where only env and ``taflor.toml`` lock a
key.
"""
