# A notes file per person in a chat (README.md). One layer on top of limited-users; agentglob/build-and-push.sh adds it.
# The build FAILS if Hermes, or the limited-users layer, no longer has a line this needs. Then update patch.py, not the check.
ARG BASE
FROM ${BASE}
COPY patch.py subscriber_notes.py /tmp/subscriber-notes/
RUN python3 /tmp/subscriber-notes/patch.py /opt/hermes && rm -r /tmp/subscriber-notes
LABEL com.agentglob.subscriber-notes="1"
