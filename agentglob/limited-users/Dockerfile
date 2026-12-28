# Per-person tool limits for chats (README.md). One layer; agentglob/build-and-push.sh adds it to every release.
# The build FAILS if Hermes no longer has a line this needs. Then update patch.py, not the check.
ARG BASE
FROM ${BASE}
COPY patch.py limited_users.py /tmp/limited-users/
RUN python3 /tmp/limited-users/patch.py /opt/hermes && rm -r /tmp/limited-users
# No plugin or package is fetched at start or on first use (patch.py turns the plugin auto-update off too).
# An Agent that needs one gets it built into the image, or HERMES_DISABLE_LAZY_INSTALLS=0 in its own env.
ENV HERMES_DISABLE_LAZY_INSTALLS=1
LABEL com.agentglob.limited-users="1"
LABEL com.agentglob.no-self-update="1"
LABEL com.agentglob.no-local-voice="1"
