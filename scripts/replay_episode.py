from __future__ import annotations

"""Replay one episode's actions in AI2-THOR with image output (verification E5).

Reloads the episode's ProcTHOR house, applies its setup, and runs every
``action`` event of ``events.jsonl`` again through the same ``Executor`` (with
the same retry index), so the Teleport poses are recomputed by the same code.
Planning, sync and LLM calls are not repeated: the actions are taken from the
log. For every AI2-THOR step it saves the agent's view next to a top-down map
with the agent marked, and it writes ``replay.md`` comparing each replayed
action (THOR actions, success, error) and the final observed state with the
log. Physics is not guaranteed to be deterministic, so differences are
reported, not hidden.

Usage (inside the container, from /workspace):
    python scripts/replay_episode.py <episode dir> [--out DIR] [--no-map]
"""

import argparse
import json
import os
import sys
from typing import List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from closed_loop.executor import Executor  # noqa: E402
from closed_loop.naming import NameMap  # noqa: E402
from closed_loop.observer import observe  # noqa: E402
from closed_loop.recovery import fmt_atom  # noqa: E402

FRAME = 400  # side of each saved image, pixels


def load_events(path: str) -> List[dict]:
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def action_attempts(events: List[dict]) -> List[tuple]:
    """(line number, event, attempt) for each action event. An action repeats
    as an L1 retry (attempt + 1) when the previous event of interest was the
    failed run of the same PDDL action; plan, sync and LLM events reset it."""
    out = []
    prev_pddl, prev_ok, attempt = None, True, 0
    for i, ev in enumerate(events, 1):
        kind = ev.get("event")
        if kind == "action":
            if ev["pddl"] == prev_pddl and not prev_ok:
                attempt += 1
            else:
                attempt = 0
            out.append((i, ev, attempt))
            prev_pddl, prev_ok = ev["pddl"], bool(ev.get("success"))
        elif kind != "failure":
            prev_pddl, prev_ok, attempt = None, True, 0
    return out


class Recorder:
    """Wraps ``sim.step`` to save a frame after every AI2-THOR action."""

    def __init__(self, sim, out_dir: str, use_map: bool):
        self.sim = sim
        self.out_dir = out_dir
        self.frames = []  # type: List[str]
        self.caption = ""
        self.n = 0
        self.map_cam = None  # type: Optional[dict]
        self._inner = sim.step
        sim.step = self.step
        if use_map:
            self._add_map_camera()

    def _add_map_camera(self) -> None:
        c = self.sim.controller
        ev = c.step(action="GetMapViewCameraProperties")
        props = ev.metadata.get("actionReturn") if ev.metadata.get("lastActionSuccess") else None
        if not props:
            print("warning: no map camera; frames show the agent view only")
            return
        props = dict(props)
        props.pop("skyboxColor", None)
        ev = c.step(action="AddThirdPartyCamera", **props)
        if ev.metadata.get("lastActionSuccess"):
            self.map_cam = props

    def _map_pixel(self, w: int, h: int) -> Optional[tuple]:
        """Agent position on the orthographic top-down image (up = +z, right = +x)."""
        cam = self.map_cam
        if not cam or not cam.get("orthographic"):
            return None
        a = self.sim.agent()["position"]
        size = float(cam["orthographicSize"])
        px = w / 2.0 + (a["x"] - cam["position"]["x"]) / (2 * size * w / h) * w
        py = h / 2.0 - (a["z"] - cam["position"]["z"]) / (2 * size) * h
        return px, py

    def snap(self, label: str) -> str:
        from PIL import Image, ImageDraw
        ev = self.sim.controller.last_event
        ego = Image.fromarray(ev.frame).resize((FRAME, FRAME))
        panels = [ego]
        if self.map_cam is not None and ev.third_party_camera_frames:
            top = Image.fromarray(ev.third_party_camera_frames[0])
            pix = self._map_pixel(top.width, top.height)
            if pix is not None:
                d = ImageDraw.Draw(top)
                r = max(4, top.width // 60)
                yaw = self.sim.agent()["rotation"]["y"]
                d.ellipse([pix[0] - r, pix[1] - r, pix[0] + r, pix[1] + r], fill=(255, 0, 0))
                import math
                d.line([pix, (pix[0] + 3 * r * math.sin(math.radians(yaw)),
                              pix[1] - 3 * r * math.cos(math.radians(yaw)))],
                       fill=(255, 0, 0), width=max(2, r // 2))
            panels.append(top.resize((FRAME, FRAME)))
        bar = 58
        img = Image.new("RGB", (FRAME * len(panels), FRAME + bar), (255, 255, 255))
        for k, p in enumerate(panels):
            img.paste(p, (k * FRAME, bar))
        d = ImageDraw.Draw(img)
        for j, text in enumerate([self.caption, label]):
            d.text((6, 4 + j * 26), text[:150], fill=(0, 0, 0))
        name = "%03d.png" % self.n
        self.n += 1
        img.save(os.path.join(self.out_dir, name))
        self.frames.append(name)
        return name

    def step(self, action: str, **kw):
        res = self._inner(action, **kw)
        tag = "ok" if res.success else "FAIL: " + (res.error or "")[:110]
        self.snap("THOR %s -> %s" % (action, tag))
        return res


def short(err: str) -> str:
    return (err or "").split(" trace:")[0].strip()[:160]


VIDEO_FPS = 10
LAST_FRAME_SECONDS = 3.0


def write_video(out_dir: str, frames: List[str], seconds_per_step: float) -> str:
    """Write the saved PNG frames as ``replay.mp4`` (MPEG-4 Part 2; OpenCV's pip
    build has no H.264 encoder). Each frame is held ``seconds_per_step`` and the
    last one LAST_FRAME_SECONDS, at VIDEO_FPS so players seek normally."""
    import cv2  # only needed here
    name = "replay.mp4"
    first = cv2.imread(os.path.join(out_dir, frames[0]))
    h, w = first.shape[:2]
    writer = cv2.VideoWriter(os.path.join(out_dir, name), cv2.VideoWriter_fourcc(*"mp4v"),
                             VIDEO_FPS, (w, h))
    if not writer.isOpened():
        raise RuntimeError("OpenCV cannot open an MP4 writer")
    try:
        for k, n in enumerate(frames):
            img = cv2.imread(os.path.join(out_dir, n))
            if img.shape[:2] != (h, w):
                img = cv2.resize(img, (w, h))
            hold = LAST_FRAME_SECONDS if k == len(frames) - 1 else seconds_per_step
            for _ in range(max(1, int(round(hold * VIDEO_FPS)))):
                writer.write(img)
    finally:
        writer.release()
    return name


def load_house(house_id: str) -> dict:
    import prior  # GPU machine only
    split, idx = house_id.rsplit("_", 1)
    return prior.load_dataset("procthor-10k")[split][int(idx)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Replay an episode in AI2-THOR with images (E5).")
    ap.add_argument("episode_dir")
    ap.add_argument("--out", default=None, help="default: <episode_dir>/replay")
    ap.add_argument("--platform", default="CloudRendering")
    ap.add_argument("--no-map", action="store_true", help="agent view only")
    ap.add_argument("--seconds-per-step", type=float, default=1.2,
                    help="how long each AI2-THOR step is shown in the video")
    args = ap.parse_args(argv)

    e_dir = args.episode_dir.rstrip("/")
    out_dir = args.out or os.path.join(e_dir, "replay")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(e_dir, "episode.json")) as f:
        spec = json.load(f)
    events = load_events(os.path.join(e_dir, "events.jsonl"))
    acts = action_attempts(events)

    from sim.thor_sim import ThorSim
    sim = ThorSim(load_house(spec["house_id"]), platform=args.platform)
    try:
        sim.reset(spec.get("setup") or [])
        names = NameMap(sim.objects(), [r.name for r in sim.rooms()])
        rec = Recorder(sim, out_dir, use_map=not args.no_map)
        rec.caption = "start: %s %s" % (spec["house_id"], spec["goal_nl"])
        rec.snap("initial state after setup")
        ex = Executor(sim, names, sim.rooms())

        rows = []
        for k, (line_no, ev, attempt) in enumerate(acts, 1):
            rec.caption = "[%d/%d] events.jsonl line %d: %s (attempt %d)" % (
                k, len(acts), line_no, ev["pddl"], attempt)
            first = len(rec.frames)
            out = ex.run(ev["pddl"], attempt)
            frames = rec.frames[first:]
            same = (out.success == bool(ev.get("success"))
                    and list(out.thor_actions) == list(ev.get("thor_actions") or [])
                    and short(out.thor_error) == short(ev.get("error", "")))
            rows.append({"line": line_no, "pddl": ev["pddl"], "attempt": attempt,
                         "log_success": bool(ev.get("success")), "replay_success": out.success,
                         "log_thor": ev.get("thor_actions"), "replay_thor": out.thor_actions,
                         "log_error": short(ev.get("error", "")),
                         "replay_error": short(out.thor_error),
                         "match": same, "frames": frames})
            print("%s line %3d %-55s log=%s replay=%s" % (
                "OK  " if same else "DIFF", line_no, ev["pddl"][:55],
                ev.get("success"), out.success))

        final = sorted(fmt_atom(a) for a in observe(sim, names))
        rec.caption = "final state"
        rec.snap("after the last action")
    finally:
        sim.stop()

    logged = next((e["state"] for e in reversed(events) if e.get("event") == "final_observation"),
                  None)
    video = None
    try:
        video = write_video(out_dir, rec.frames, args.seconds_per_step)
    except Exception as e:  # noqa: BLE001
        print("warning: video not written: %s" % e)

    n_match = sum(r["match"] for r in rows)
    lines = ["# Replay of %s" % e_dir, "",
             "- House: %s; goal: %s" % (spec["house_id"], spec["goal_nl"]),
             "- Actions replayed: %d; matching the log: %d" % (len(rows), n_match),
             "- Images: %d PNG in this folder%s" % (
                 len(rec.frames), ("; video `%s`" % video) if video else ""),
             "- Left panel: the agent's view; right panel: top-down map, red dot = agent "
             "(line = facing)." if rec.map_cam else "- Panel: the agent's view.", ""]
    if logged is not None:
        miss, extra = sorted(set(logged) - set(final)), sorted(set(final) - set(logged))
        lines += ["## Final observed state vs the log", "",
                  "- Identical: %s" % ("yes" if not miss and not extra else "no"),
                  "- In the log only: %s" % (", ".join(miss) or "none"),
                  "- In the replay only: %s" % (", ".join(extra) or "none"), ""]
    lines += ["## Actions", "",
              "| line | PDDL action | attempt | log | replay | match | frames |",
              "|---|---|---|---|---|---|---|"]
    for r in rows:
        def res(ok, err):
            return "ok" if ok else "fail: " + err.replace("|", "/")[:70]
        lines.append("| %d | `%s` | %d | %s | %s | %s | %s |" % (
            r["line"], r["pddl"], r["attempt"], res(r["log_success"], r["log_error"]),
            res(r["replay_success"], r["replay_error"]), "yes" if r["match"] else "**no**",
            ", ".join(r["frames"])))
    with open(os.path.join(out_dir, "replay.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(out_dir, "replay.json"), "w") as f:
        json.dump({"rows": rows, "final_state": final}, f, indent=1)
    print("matching actions: %d/%d; report: %s" % (n_match, len(rows),
                                                   os.path.join(out_dir, "replay.md")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
