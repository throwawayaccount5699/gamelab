#!/bin/sh
# Gives Claude Code the header for 21st.dev, from the macOS keychain. The key is never in a file or in the repository.
# The maintainer stores it once, and is asked for it without it being shown:
#     security add-generic-password -a "$USER" -s gamelab-21st -w
# Without a key the server gets no header: the designer then works without 21st.
key=$(security find-generic-password -s gamelab-21st -w 2>/dev/null) || { echo '{}'; exit 0; }
printf '{"x-api-key": "%s"}\n' "$key"
