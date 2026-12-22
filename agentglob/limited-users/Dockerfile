# Per-person tool limits for chats (README.md). One layer; agentglob/build-and-push.sh adds it to every release.
# The build FAILS if Hermes no longer has a line this needs. Then update patch.py, not the check.
ARG BASE
FROM ${BASE}
COPY patch.py limited_users.py /tmp/limited-users/
RUN python3 /tmp/limited-users/patch.py /opt/hermes && rm -r /tmp/limited-users
LABEL com.agentglob.limited-users="1"
