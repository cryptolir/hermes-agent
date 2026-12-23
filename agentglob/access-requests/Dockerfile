# Someone who may not write to the Agent can ask to be let in (README.md). One layer; agentglob/build-and-push.sh adds it.
# The build FAILS if Hermes no longer has a line this needs. Then update patch.py, not the check.
ARG BASE
FROM ${BASE}
COPY patch.py access_requests.py /tmp/access-requests/
RUN python3 /tmp/access-requests/patch.py /opt/hermes && rm -r /tmp/access-requests
LABEL com.agentglob.access-requests="1"
