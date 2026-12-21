# A Hermes image that can send WhatsApp messages through AgentGlob's router instead of straight to Meta.
# One layer on top of upstream's own image. agentglob/build-and-push.sh adds it to every release.
#
# The build FAILS if Hermes no longer has the line this replaces. Then update patch.py, not the check.
ARG BASE
FROM ${BASE}
COPY patch.py /tmp/patch.py
RUN python3 /tmp/patch.py /opt/hermes && rm /tmp/patch.py
# The dashboard refuses to connect WhatsApp to an Agent whose image lacks this label.
LABEL com.agentglob.whatsapp-router="1"
# The dashboard says "upgrade this Agent" for the contact when this one is missing.
LABEL com.agentglob.whatsapp-contact="1"
