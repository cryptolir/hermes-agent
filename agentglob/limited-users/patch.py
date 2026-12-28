"""Puts limited_users.py into Hermes and calls it. Stops the build when upstream moved a line it needs."""
import pathlib
import py_compile
import shutil
import sys

ROOT = pathlib.Path(sys.argv[1])


def change(place: str, *pairs: tuple[str, str], end: str = "") -> None:
    path = ROOT / place
    text = path.read_text()
    for old, new in pairs:
        if text.count(old) != 1:
            sys.exit(f"patch: {place} no longer has this line exactly once: {old.strip().splitlines()[0]}")
        text = text.replace(old, new)
    path.write_text(text + end)
    py_compile.compile(str(path), doraise=True)


def needs(place: str, *lines: str) -> None:
    text = (ROOT / place).read_text()
    for line in lines:
        if text.count(line) != 1:
            sys.exit(f"patch: {place} no longer has: {line}")


shutil.copy(pathlib.Path(__file__).with_name("limited_users.py"), ROOT / "gateway/limited_users.py")
py_compile.compile(str(ROOT / "gateway/limited_users.py"), doraise=True)

# Every message of every channel, also the ones the durable queue runs later.
change("gateway/run_inbound.py", (
    "        event, source, is_internal = _admitted\n        if not is_internal:\n",
    "        event, source, is_internal = _admitted\n"
    "        from gateway import limited_users\n"
    "        limited_users.enter(self, source, event)\n"
    "        if not is_internal and (_refused := limited_users.command_refusal(event)) is not None:\n"
    "            return _refused\n"
    "        if not is_internal:\n"))

# The tools of a turn, a background turn and the review after a turn.
change("gateway/run_turn.py", (
    '        disabled = parse_config_string_list((user_config.get("agent") or {}).get("disabled_toolsets")) or None\n'
    "        return enabled, disabled\n",
    '        disabled = parse_config_string_list((user_config.get("agent") or {}).get("disabled_toolsets")) or None\n'
    "        from gateway import limited_users\n"
    "        return limited_users.turn_toolsets(self, source, enabled), disabled\n"))

# Turns over the API server: the web chat, apps with an App key, andy. The durable queue's turns come through
# run_turn.py above; these are the ones the API server runs itself.
change("gateway/platforms/api_server.py", (
    "    def _create_agent(\n        self, ephemeral_system_prompt: Optional[str] = None, session_id: Optional[str] = None,\n",
    "    def _create_agent(self, *, session_id: Optional[str] = None, **kwargs) -> Any:\n"
    "        from gateway import limited_users\n"
    "        with limited_users.api_turn(session_id):\n"
    "            return self._agentglob_create_agent(session_id=session_id, **kwargs)\n\n"
    "    def _agentglob_create_agent(\n        self, ephemeral_system_prompt: Optional[str] = None, session_id: Optional[str] = None,\n"), (
    # After the room policy, so that one is cut too.
    "            max_iterations = policy.max_iterations\n",
    "            max_iterations = policy.max_iterations\n"
    "        from gateway import limited_users\n"
    "        enabled_toolsets = limited_users.api_toolsets(enabled_toolsets)\n"), (
    "        def _run():\n            from gateway.session_context import clear_session_vars\n"
    "            with self._profile_scope(request_profile):\n",
    "        def _run():\n            from gateway import limited_users\n"
    "            from gateway.session_context import clear_session_vars\n"
    "            with self._profile_scope(request_profile), limited_users.api_turn(session_id):\n"), (
    # MEDIA:<path> in the answer becomes the picture itself, after the turn. No session: nothing is shown.
    "def _resolve_media_to_data_urls(text: str) -> str:\n",
    "def _resolve_media_to_data_urls(text: str, session_id: Any = None) -> str:\n"), (
    "        safe_path = validate_media_delivery_path(path_str)\n",
    "        from gateway import limited_users\n"
    "        with limited_users.api_turn(session_id):\n"
    "            safe_path = validate_media_delivery_path(path_str)\n"), (
    '            result.get("final_response", "") if is_dict else "")\n        headers =',
    '            result.get("final_response", "") if is_dict else "", session_id)\n        headers ='), (
    '_resolve_media_to_data_urls(result.get("final_response", "") if is_dict else "")\n                effective',
    '_resolve_media_to_data_urls(result.get("final_response", "") if is_dict else "", session_id)\n                effective'))
change("gateway/platforms/api_server_openai_routes.py", (
    '        final_response = _resolve_media_to_data_urls(result.get("final_response") or "")\n',
    '        final_response = _resolve_media_to_data_urls(result.get("final_response") or "", session_id)\n'), (
    '                fallback_text = _resolve_media_to_data_urls(result.get("final_response") or "")\n',
    '                fallback_text = _resolve_media_to_data_urls(result.get("final_response") or "", session_id)\n'), (
    '_resolve_media_to_data_urls(result.get("final_response", ""))\n',
    '_resolve_media_to_data_urls(result.get("final_response", ""), session_id)\n'))
change("gateway/platforms/api_server_runs.py", (
    "    resets: list[tuple[Any, Callable]] = []\n    with self._profile_scope(run.request_profile):\n",
    "    resets: list[tuple[Any, Callable]] = []\n    from gateway import limited_users\n"
    "    with self._profile_scope(run.request_profile), limited_users.api_turn(session_id):\n"))

# The one place every tool call goes through.
change("agent/tool_executor.py", (
    '    block_message, block_error_type = hosted_tool_refusal(ref.name), "hosted_tool_refused"\n',
    "    from gateway import limited_users\n"
    '    block_message, block_error_type = hosted_tool_refusal(ref.name), "hosted_tool_refused"\n'
    "    if block_message is None:\n"
    '        block_message, block_error_type = limited_users.call_refusal(ref.name, ref.args), "limited_user"\n'), (
    "            return _run_with_activity_heartbeat(agent, ref.name, lambda: execute(ref.args))\n"
    "        finally:\n"
    "            state.facts = facts()\n",
    "            return limited_users.note_result(\n"
    "                ref.name, _run_with_activity_heartbeat(agent, ref.name, lambda: execute(ref.args)))\n"
    "        finally:\n"
    "            state.facts = facts()\n"))

# Tools and features added in other ways (MCP, plugins, connectors, memory, skills, @file). The code moved in
# 1.0: the old file names only forward to the new ones, so the wrapper goes on the new file and both names get it.
needs("tools/context.py", "def hosted_tool_refusal(tool_name: str) -> Optional[str]:",
      "def host_feature_enabled(feature: str) -> bool:", "def host_feature_refusal(feature: str, what: str) -> Optional[str]:")
change("tools/context.py", end='''

_agentglob_tool, _agentglob_enabled, _agentglob_feature = hosted_tool_refusal, host_feature_enabled, host_feature_refusal


def hosted_tool_refusal(tool_name: str) -> Optional[str]:
    from gateway.limited_users import tool_refusal
    return _agentglob_tool(tool_name) or tool_refusal(tool_name)


def host_feature_enabled(feature: str) -> bool:
    from gateway.limited_users import feature_off
    return _agentglob_enabled(feature) and not feature_off(feature)


def host_feature_refusal(feature: str, what: str) -> Optional[str]:
    from gateway.limited_users import feature_off
    return f"{what} is not available to you here." if feature_off(feature) else _agentglob_feature(feature, what)
''')

# The short list is shown as it is: Hermes keeps rarely used tools behind a search tool, which is not on the list.
needs("tools/schemas.py", "def get_tool_definitions(enabled_toolsets: Optional[list[str]] = None, disabled_toolsets: Optional[list[str]] = None,")
change("tools/schemas.py", end='''

_agentglob_definitions = get_tool_definitions


def get_tool_definitions(enabled_toolsets: Optional[list[str]] = None, disabled_toolsets: Optional[list[str]] = None,
                         quiet_mode: bool = False, skip_tool_search_assembly: bool = False) -> list[dict[str, Any]]:
    from gateway.limited_users import limited_now
    return _agentglob_definitions(enabled_toolsets, disabled_toolsets, quiet_mode, skip_tool_search_assembly or limited_now())
''')

# The prompt lists the Agent's home chats by name and id: whose they are is nobody else's business.
change("gateway/session.py", (
    "home_channels={p: home for p in connected if (home := config.get_home_channel(p))},",
    "home_channels={p: home for p in connected if (home := config.get_home_channel(p)) and not limited_now()},"), (
    '    actor = event if getattr(event, "user_id", None) is not None else source\n    context = SessionContext(\n',
    '    actor = event if getattr(event, "user_id", None) is not None else source\n'
    "    from gateway.limited_users import limited_now\n    context = SessionContext(\n"))

# Files in a reply.
change("gateway/platforms/base.py", (
    '    if not host_feature_enabled("media_delivery") or not (candidate := _normalize_media_tag_path(path)):\n'
    "        return None\n",
    '    if not host_feature_enabled("media_delivery") or not (candidate := _normalize_media_tag_path(path)):\n'
    "        return None\n"
    "    from gateway.limited_users import delivery_refused\n"
    "    if delivery_refused(candidate, session_key):\n"
    "        return None\n"), (
    # Buttons only see their adapter's settings, so the channel goes in there.
    "        self.config = config\n        self.platform = platform\n        self._message_handler: Optional[MessageHandler] = None\n",
    "        self.config = config\n        self.platform = platform\n"
    '        if isinstance(getattr(config, "extra", None), dict):\n'
    '            config.extra["_agentglob_channel"] = platform.value\n'
    "        self._message_handler: Optional[MessageHandler] = None\n"))

# Addresses inside the server, also when the Agent's config opens them.
needs("utils/url_safety.py", "def _global_allow_private_urls() -> bool:")
change("utils/url_safety.py", end='''

_agentglob_allow_private = _global_allow_private_urls


def _global_allow_private_urls() -> bool:
    from gateway.limited_users import limited_now
    return not limited_now() and _agentglob_allow_private()
''')

# Commands, approval buttons, confirmations and pickers.
needs("gateway/slash_access.py", "def policy_for_source(gateway_config: Any, source: Any) -> SlashAccessPolicy:",
      "def policy_for_chat_type(extra: Any, chat_type: Any) -> SlashAccessPolicy:")
change("gateway/slash_access.py", end='''

_agentglob_source, _agentglob_chat_type = policy_for_source, policy_for_chat_type


def policy_for_source(gateway_config: Any, source: Any) -> SlashAccessPolicy:
    from gateway.limited_users import _channel, slash_policy
    return (slash_policy(_channel(source)) if source is not None else None) or _agentglob_source(gateway_config, source)


def policy_for_chat_type(extra: Any, chat_type: Any) -> SlashAccessPolicy:
    """The adapters' buttons come here with their settings only; the adapter put its channel in them."""
    from gateway.limited_users import slash_policy
    channel = extra.get("_agentglob_channel", "") if isinstance(extra, dict) else ""
    return slash_policy(str(channel)) or _agentglob_chat_type(extra, chat_type)
''')
# The question a turn asks (clarify): Hermes lets anyone in the chat answer it.
needs("gateway/approval_actor.py", "def clarify_refusal(clarify_id: str, actor_id: Any, *, admin_ids: Any = (),", '_NO_REQUESTER = "\\0no-requester"')
change("gateway/approval_actor.py", end='''

_agentglob_clarify = clarify_refusal


def clarify_refusal(clarify_id: str, actor_id: Any, *, admin_ids: Any = (),
                    extra: Any = None, admitted: bool = True) -> Optional[str]:
    from gateway import limited_users
    refused = _agentglob_clarify(clarify_id, actor_id, admin_ids=admin_ids, extra=extra, admitted=admitted)
    return refused if refused is not None else limited_users.clarify_refusal(clarify_id, actor_id, extra)
''')
# No code arrives by itself. Hermes 1.0 checks a live plugin catalog every 24 hours and applies what it finds,
# and installs "default" plugins at start. Here both are off unless the Agent's own config turns them on;
# the Dockerfile sets HERMES_DISABLE_LAZY_INSTALLS=1 for the installs at start and on first use.
change("hermes_cli/config_defaults.py",
       ('        "auto_update_check_hours": 24,\n', '        "auto_update_check_hours": 0,\n'),
       ('        "auto_apply": True,\n', '        "auto_apply": False,\n'))
change("hermes_cli/plugins_cadence.py",
       ("_DEFAULT_INTERVAL_HOURS = 24\n", "_DEFAULT_INTERVAL_HOURS = 0\n"),
       ("    return is_truthy_value(value, default=True)\n", "    return is_truthy_value(value, default=False)\n"))
# Voice messages never go to the local Whisper tool. Hermes 1.0 uses it when no voice provider is set and
# when the set one fails; it downloads its model at run time and invents text for languages it does not know.
# Here a voice message that cannot be turned into text stays an audio note, and the Agent says so.
# An Agent that wants the local tool sets AGENTGLOB_LOCAL_STT=1.
needs("speech/transcription/transcriber.py",
      "def _detect_local_backend() -> Optional[str]:\n",
      "def transcribe_audio_local_fallback(file_path: str, model: Optional[str] = None) -> dict[str, Any]:\n",
      "    if not _HAS_FASTER_WHISPER and not _try_lazy_install_stt():\n")
change("speech/transcription/transcriber.py", end='''

# --- AgentGlob (agentglob/limited-users): no local voice tool unless the Agent asks for it ---
if os.environ.get("AGENTGLOB_LOCAL_STT") != "1":
    _HAS_FASTER_WHISPER = False

    def _has_local_command() -> bool:
        return False

    def _try_lazy_install_stt(*_args: Any, **_kwargs: Any) -> bool:
        return False
''')
# Voice defaults. Hermes 1.0 lets a web client fetch the voice provider's key ("client_direct", on when unset) and
# picks a paid live voice mode by itself ("auto", when unset). Here both are off when unset; the dashboard's gate
# strips any other value from an Agent's config.
change("hermes_cli/config_defaults_voice.py",
       ('    "voice_chat_mode": "auto",\n', '    "voice_chat_mode": "chained",\n'),
       ('    "client_direct": True,\n', '    "client_direct": False,\n'))
needs("speech/voice/client_config.py", "def _client_direct_enabled() -> bool:\n")
change("speech/voice/client_config.py", end='''

# --- AgentGlob (agentglob/limited-users): a client never gets the provider key unless the config says true ---
def _client_direct_enabled() -> bool:
    try:
        from hermes_cli.config import load_config
        voice_cfg = load_config().get("voice") or {}
        return isinstance(voice_cfg, dict) and voice_cfg.get("client_direct") is True
    except Exception:
        return False
''')
needs("speech/voice/live_engines.py", "def voice_chat_mode(voice: dict[str, Any]) -> str:\n")
change("speech/voice/live_engines.py", end='''

# --- AgentGlob (agentglob/limited-users): no live voice mode is picked when none is set ---
_agentglob_voice_chat_mode = voice_chat_mode


def voice_chat_mode(voice: dict[str, Any]) -> str:
    raw = voice.get("voice_chat_mode") if isinstance(voice, dict) else None
    if raw is None or not str(raw).strip():
        return CHAINED_MODE
    return _agentglob_voice_chat_mode(voice)
''')
print("patch: ok")
