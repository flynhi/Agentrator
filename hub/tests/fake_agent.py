"""A pretend coding agent for terminal tests. It draws screens the way Claude
Code does, so the real detection rules apply: idle prompt, a working spinner,
and a permission question."""

import os
import sys
import time


def draw(body: str, footer: str) -> None:
    sys.stdout.write("\x1b[2J\x1b[H" + body + "\r\n> \r\n" + footer + "\r\n")
    sys.stdout.flush()


sys.stdout.write("\x1b]0;Fake agent\x07")
config = os.environ.get("CLAUDE_CONFIG_DIR")
draw("Welcome to the fake agent" + (f"\r\nconfig: {config}" if config else ""), "? for shortcuts")
for line in sys.stdin:
    text = line.strip().replace("\x1b[200~", "").replace("\x1b[201~", "")
    if not text:
        continue
    if text == "ask":
        draw("Bash command: ls", "Do you want to proceed?\r\n❯ 1. Yes\r\n  2. No\r\nEnter to confirm · Esc to cancel")
        answer = sys.stdin.readline().strip()
        text = "work after " + answer
    for i in range(3):
        draw("You asked: " + text, f"✻ Thinking… ({i}s · esc to interrupt)")
        time.sleep(0.3)
    draw("You asked: " + text + "\r\nAnswer: finished " + text, "? for shortcuts")
