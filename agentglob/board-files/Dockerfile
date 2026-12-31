# PDF files shared by the members of a board (README.md). One layer on top of subscriber-notes and access-requests.
# The build FAILS if Hermes, or a layer below, no longer has a line this needs. Then update patch.py, not the check.
ARG BASE
FROM ${BASE}
COPY patch.py board_files.py board_files_reader.py board_tasks.py board_page.py /tmp/board-files/
RUN python3 /tmp/board-files/patch.py /opt/hermes && rm -r /tmp/board-files
LABEL com.agentglob.board-files="1" com.agentglob.board-tasks="1" com.agentglob.board-page="1"
