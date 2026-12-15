#!/bin/bash
# Answer the file-bridge LLM requests of `delta_closed_loop.py -m bridge:<name>`
# with a fresh, headless Claude Code session per request.
#
# Runs on the host (where the Claude Code login lives); the experiment itself
# runs in the container and only exchanges JSON files with this script.
#
# Each request is answered in isolation, like an API call:
#   * a new session per request (--no-session-persistence), so nothing carries over;
#   * no tools, no MCP servers, no user/project settings, an empty working
#     directory, so the model sees only the request's messages;
#   * the request's system message replaces Claude Code's system prompt.
# A chat with earlier turns (the Stage 1-4 chain) is sent as one prompt that
# quotes the earlier turns, then asks for the reply to the last user message.
#
# Usage: BRIDGE_MODEL=<claude model id> bash scripts/bridge_responder.sh <bridge dir>
set -u

DIR=${1:?bridge dir}
MODEL=${BRIDGE_MODEL:?set BRIDGE_MODEL}
EMPTY=${BRIDGE_EMPTY_CWD:-$(mktemp -d)}
REQ="$DIR/requests"; RES="$DIR/responses"; META="$DIR/meta"
mkdir -p "$REQ" "$RES" "$META" "$DIR/done"

log() { echo "$(date -Is) $*"; }

render_prompt() {  # all non-system messages -> one prompt
    jq -r '
      [.messages[] | select(.role != "system")] as $m
      | if ($m | length) == 1 then $m[0].content
        else
          "Earlier turns of this conversation:\n\n"
          + ([$m[:-1][] | "<turn role=\"" + .role + "\">\n" + .content + "\n</turn>"] | join("\n\n"))
          + "\n\nReply, as the assistant, to this latest user message:\n\n"
          + $m[-1].content
        end' "$1"
}

answer() {  # $1 request file; writes the response file; returns non-zero on failure
    local f=$1 id sys out
    id=$(jq -r .id "$f")
    sys=$(jq -r '[.messages[] | select(.role == "system") | .content] | join("\n\n")' "$f")
    [ -n "$sys" ] || sys="You are a helpful assistant."
    out="$META/$id.json"
    render_prompt "$f" | (cd "$EMPTY" && timeout 900 claude -p --model "$MODEL" \
        --tools "" --strict-mcp-config --setting-sources "" --no-session-persistence \
        --system-prompt "$sys" --output-format json) > "$out.tmp" 2> "$out.err"
    if ! jq -e '.is_error == false and (.result | type == "string") and (.result | length > 0)' \
            "$out.tmp" > /dev/null 2>&1; then
        log "FAIL $id: $(head -c 300 "$out.tmp" "$out.err" | tr '\n' ' ')"
        return 1
    fi
    mv "$out.tmp" "$out"; rm -f "$out.err"
    jq -n --arg id "$id" --slurpfile r "$out" '{id: $id, content: $r[0].result}' > "$RES/.$id.tmp" \
        && mv "$RES/.$id.tmp" "$RES/$id.json"
    log "ok $id ($(jq -r '.usage.output_tokens' "$out") out tokens)"
}

log "responder start: dir=$DIR"
while true; do
    f=$(ls -1tr "$REQ"/*.json 2>/dev/null | head -1)
    if [ -z "$f" ]; then sleep 2; continue; fi
    id=$(basename "$f" .json)
    [ -e "$RES/$id.json" ] && { sleep 1; continue; }  # answered, not yet collected
    tries=0
    until answer "$f"; do
        tries=$((tries + 1))
        [ -e "$f" ] || break  # the client gave up on it
        sleep $(( tries < 5 ? 30 : 300 ))  # usage limit or transient error
    done
done
