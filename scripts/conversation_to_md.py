"""Convert a Claude Code session transcript (JSONL) into a readable markdown log.

Used as a Claude Code Stop hook: the hook payload arrives on stdin as JSON with
a ``transcript_path`` field. Can also be run by hand:

    python scripts/conversation_to_md.py --transcript <path.jsonl> [--out <file.md>]

Only the conversation itself is kept: messages typed by the user (including
slash commands and messages sent mid-turn) and the assistant's visible text
replies. Tool calls, tool results, thinking and system context are dropped.
"""
import argparse
import json
import os
import re
import sys

DEFAULT_OUT = os.path.join("docs", "superpowers", "conversation-log.md")


def _user_text(content: str):
    """Return the user-visible text of a string user message, or None to skip."""
    if "<command-name>" in content:
        name = re.search(r"<command-name>(.*?)</command-name>", content, re.S)
        args = re.search(r"<command-args>(.*?)</command-args>", content, re.S)
        name = name.group(1).strip() if name else ""
        args = args.group(1).strip() if args else ""
        return (name + "\n\n" + args).strip()
    if content.lstrip().startswith("<"):
        # local command output, system notices, etc.
        return None
    return content.strip() or None


def parse(transcript_path: str):
    """Yield (role, timestamp, text) in order."""
    with open(transcript_path, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if d.get("isSidechain"):
                continue
            t = d.get("type")
            ts = d.get("timestamp", "")
            if t == "user" and not d.get("isMeta"):
                c = d.get("message", {}).get("content")
                if isinstance(c, str):
                    text = _user_text(c)
                    if text:
                        yield "user", ts, text
            elif t == "attachment":
                a = d.get("attachment", {})
                if a.get("type") == "queued_command" and \
                        a.get("origin", {}).get("kind") == "human" and a.get("prompt"):
                    yield "user", ts, a["prompt"].strip()
            elif t == "assistant":
                c = d.get("message", {}).get("content")
                if isinstance(c, list):
                    for block in c:
                        if block.get("type") == "text" and block.get("text", "").strip():
                            yield "assistant", ts, block["text"].strip()


def render(entries):
    lines = ["# 對話紀錄", "",
             "> 此檔由 `scripts/conversation_to_md.py` 於每輪對話結束時自動產生（Claude Code Stop hook），請勿手動編輯。",
             ""]
    prev = None
    for role, ts, text in entries:
        if role != prev:
            who = "使用者" if role == "user" else "Claude"
            lines += ["---", "", "### {}  <sub>{}</sub>".format(who, ts[:19].replace("T", " ")), ""]
        lines += [text, ""]
        prev = role
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--transcript")
    ap.add_argument("--out")
    args = ap.parse_args()

    transcript = args.transcript
    if transcript is None and not sys.stdin.isatty():
        try:
            transcript = json.load(sys.stdin).get("transcript_path")
        except json.JSONDecodeError:
            transcript = None
    if not transcript or not os.path.isfile(transcript):
        sys.exit("No transcript found")

    root = os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd())
    out = args.out or os.path.join(root, DEFAULT_OUT)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(render(parse(transcript)))


if __name__ == "__main__":
    main()
