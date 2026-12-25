"""Puts access_requests.py into Hermes and calls it. Stops the build when upstream moved a line it needs."""
import pathlib
import py_compile
import shutil
import sys

ROOT = pathlib.Path(sys.argv[1])


def change(place: str, old: str, new: str) -> None:
    path = ROOT / place
    text = path.read_text()
    if text.count(old) != 1:
        sys.exit(f"patch: {place} no longer has this exactly once: {old.strip().splitlines()[0]}")
    path.write_text(text.replace(old, new))
    py_compile.compile(str(path), doraise=True)


module = ROOT / "gateway/access_requests.py"
if module.exists():
    sys.exit("patch: gateway/access_requests.py is already there")
shutil.copy(pathlib.Path(__file__).with_name("access_requests.py"), module)
py_compile.compile(str(module), doraise=True)

# Telegram: the check before anything is downloaded or read. A stranger goes no further.
change("plugins/platforms/telegram/adapter.py",
       '''        if source.chat_type != "dm":
            return False
        # Bound-handler ``__self__`` is None under multiplex; ``gateway_runner`` survives that wrapping.
''',
       '''        if source.chat_type != "dm":
            return False
        from gateway.access_requests import ask, enabled
        if enabled("telegram"):
            if not source.is_bot:
                ask(self, "telegram", source.chat_id, source.user_id, source.user_name, text)
            return False
        # Bound-handler ``__self__`` is None under multiplex; ``gateway_runner`` survives that wrapping.
''')

change("plugins/platforms/telegram/adapter.py", "def _should_pass_unauthorized_dm_for_pairing(self, source) -> bool:",
       "def _should_pass_unauthorized_dm_for_pairing(self, source, text: Any = None) -> bool:")
change("plugins/platforms/telegram/adapter.py", "return self._should_pass_unauthorized_dm_for_pairing(source)",
       "return self._should_pass_unauthorized_dm_for_pairing(source, message.text or message.caption)")

# Slack: the same, in a direct message with one person (D...), not in a group message or a channel.
change("plugins/platforms/slack/adapter.py",
       '''                "[Slack] Early reject of unauthorized user %s in channel %s", user_id, channel_id)
        return decision is False
''',
       '''                "[Slack] Early reject of unauthorized user %s in channel %s", user_id, channel_id)
            if is_dm and not is_bot and str(channel_id).startswith("D"):
                from gateway.access_requests import ask
                ask(self, "slack", channel_id, user_id, text=text)
        return decision is False
''')
change("plugins/platforms/slack/adapter.py",
       "            thread_id: Optional[str] = None, is_bot: bool = False) -> bool:\n        \"\"\"True (logged) when the sender is definitively",
       "            thread_id: Optional[str] = None, is_bot: bool = False, text: Any = \"\") -> bool:\n        \"\"\"True (logged) when the sender is definitively")
change("plugins/platforms/slack/adapter.py", "is_dm, thread_id=thread_ts, is_bot=sender_is_bot):", "is_dm, thread_id=thread_ts, is_bot=sender_is_bot, text=original_text):")
change("plugins/platforms/slack/adapter.py", "is_dm, thread_id=thread_id)\n        if rejected and not is_dm:", "is_dm, thread_id=thread_id, text=text)\n        if rejected and not is_dm:")

# Where strangers can ask, Hermes sends no pairing code: a code could be approved by the Agent itself.
change("gateway/authz_mixin.py",
       '''        config = getattr(self, "config", None)
        if (
            config and hasattr(config, "get_unauthorized_dm_behavior") and platform
''',
       '''        config = getattr(self, "config", None)
        from gateway.access_requests import enabled
        if platform and enabled(platform.value):
            return "ignore"
        if (
            config and hasattr(config, "get_unauthorized_dm_behavior") and platform
''')

# A direct message the adapter let through, such as a slash command on Slack.
change("gateway/run_inbound.py",
       '''        from hermes_constants import display_hermes_home
        platform_name = source.platform.value if source.platform else "unknown"
        hint = unauthorized_owner_hint(
''',
       '''        from hermes_constants import display_hermes_home
        platform_name = source.platform.value if source.platform else "unknown"
        from gateway.access_requests import ask
        if ask(self._delivery_adapter_for(source), platform_name, source.chat_id, source.user_id, source.user_name):
            return
        hint = unauthorized_owner_hint(
''')
print("patch: ok")
