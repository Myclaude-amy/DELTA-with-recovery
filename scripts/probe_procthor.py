from __future__ import annotations

import argparse
import json
import os
import traceback

NEEDED_TYPES = [
    "Plate", "Fork", "ButterKnife", "Spoon", "Cup", "Candle", "DiningTable",
    "GarbageCan", "TissueBox", "Newspaper", "Bowl", "Mug", "SinkBasin",
    "Faucet", "Cloth", "Towel", "LaundryHamper", "Bed",
]

CHECK_KEYS = [
    "PickupObject", "PutObject_DiningTable", "PutObject_GarbageCan",
    "OpenObject", "CloseObject", "DirtyObject", "Faucet_cleans", "CleanObject",
]

PICKUP_TYPES = ["Plate", "Cup", "Mug", "Bowl", "Fork", "Spoon", "ButterKnife",
                "Candle", "TissueBox", "Newspaper", "Cloth", "Towel"]
DIRTYABLE_TYPES = ["Plate", "Cup", "Mug", "Bowl", "Fork", "Spoon", "ButterKnife",
                   "Cloth", "Towel"]


def objs(controller):
    return controller.last_event.metadata["objects"]


def find(controller, object_type=None, pred=None, object_id=None):
    for o in sorted(objs(controller), key=lambda x: x["objectId"]):
        if object_id is not None and o["objectId"] != object_id:
            continue
        if object_type is not None and o["objectType"] != object_type:
            continue
        if pred is not None and not pred(o):
            continue
        return o
    return None


def get(controller, object_id):
    return find(controller, object_id=object_id)


def step_ok(event, what):
    if not event.metadata["lastActionSuccess"]:
        raise RuntimeError("%s failed: %s" % (what, event.metadata.get("errorMessage", "")))
    return event


def go_near(controller, object_id, what="teleport"):
    """Teleport the agent to an interactable pose for the object (not navigation)."""
    ev = controller.step(action="GetInteractablePoses", objectId=object_id)
    step_ok(ev, "GetInteractablePoses(%s)" % object_id)
    poses = ev.metadata["actionReturn"]
    if not poses:
        raise RuntimeError("no interactable poses for %s" % object_id)
    last = None
    for p in poses[:10]:
        ev = controller.step(
            action="Teleport",
            position=dict(x=p["x"], y=p["y"], z=p["z"]),
            rotation=dict(x=0, y=p["rotation"], z=0),
            horizon=p["horizon"],
            standing=p.get("standing", True),
        )
        if ev.metadata["lastActionSuccess"]:
            return ev
        last = ev
    raise RuntimeError("%s failed: %s" % (what, last.metadata.get("errorMessage", "") if last else "no pose"))


OPEN_PREFERRED = ["Cabinet", "Drawer", "Fridge", "Microwave"]


def run_check(results, key, fn, extra=None):
    try:
        fn()
        results[key] = {"ok": True, "error": ""}
    except Exception as e:  # noqa: BLE001
        results[key] = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
    if extra is not None and extra.get(key):
        results[key].update(extra[key])
        traceback.print_exc()


def reachable_candidates(controller, types, exclude_in=None):
    """Pickupable objects of the given types, those not inside a closed openable first."""
    by_id = {o["objectId"]: o for o in objs(controller)}

    def in_closed(o):
        for pid in (o.get("parentReceptacles") or []):
            p = by_id.get(pid)
            if p is not None and p.get("openable") and not p.get("isOpen"):
                return True
        return False

    def in_excluded(o):
        return bool(exclude_in) and any(
            by_id.get(pid) is not None and by_id[pid]["objectType"] in exclude_in
            for pid in (o.get("parentReceptacles") or []))

    cands = [o for o in sorted(by_id.values(), key=lambda x: x["objectId"])
             if o["objectType"] in types and o.get("pickupable")]
    good = [o for o in cands if not in_closed(o) and not in_excluded(o)]
    rest = [o for o in cands if o not in good]
    return good + rest


def pick_up_any(controller, extra_key_store=None):
    """Try several candidates until PickupObject succeeds; return the held object."""
    errors = []
    for o in reachable_candidates(controller, PICKUP_TYPES)[:8]:
        try:
            pick_up(controller, o)
            cur = get(controller, o["objectId"])
            if cur is None or not cur.get("isPickedUp"):
                raise RuntimeError("isPickedUp not set after PickupObject")
            return cur
        except Exception as e:  # noqa: BLE001
            errors.append("%s: %s" % (o["objectId"], e))
    raise RuntimeError("no candidate could be picked up; tried: %s" % " | ".join(errors) if errors
                       else "no pickupable object of needed types in house")


def pick_up(controller, obj):
    go_near(controller, obj["objectId"])
    ev = controller.step(action="PickupObject", objectId=obj["objectId"])
    return step_ok(ev, "PickupObject(%s)" % obj["objectId"])


def put_on(controller, held_id, receptacle_id):
    go_near(controller, receptacle_id)
    ev = controller.step(action="PutObject", objectId=receptacle_id)
    step_ok(ev, "PutObject(%s)" % receptacle_id)
    o = get(controller, held_id)
    if o is None or receptacle_id not in (o.get("parentReceptacles") or []):
        raise RuntimeError("%s not in parentReceptacles of %s after PutObject: %s"
                           % (held_id, receptacle_id, o and o.get("parentReceptacles")))


def run_checks(controller):
    results = {}
    state = {}
    extra = {}

    def t_pickup():
        cur = pick_up_any(controller)
        state["pick_id"] = cur["objectId"]
        extra["PickupObject"] = {"object": cur["objectId"], "objectType": cur["objectType"]}

    def t_put(receptacle_type, key):
        def inner():
            r = find(controller, receptacle_type)
            if r is None:
                raise RuntimeError("no %s in house" % receptacle_type)
            held = None
            for o in objs(controller):
                if o.get("isPickedUp"):
                    held = o
                    break
            if held is None:
                held = pick_up_any(controller)
            extra[key] = {"object": held["objectId"], "objectType": held["objectType"]}
            put_on(controller, held["objectId"], r["objectId"])
        return inner

    def t_open():
        def closed_rec(x):
            return x.get("openable") and x.get("receptacle") and not x.get("isOpen")
        o = None
        for t in OPEN_PREFERRED:
            o = find(controller, t, pred=closed_rec)
            if o is not None:
                break
        if o is None:
            o = find(controller, pred=closed_rec)
        if o is None:
            raise RuntimeError("no closed openable receptacle")
        state["open_id"] = o["objectId"]
        extra["OpenObject"] = {"object": o["objectId"], "objectType": o["objectType"]}
        go_near(controller, o["objectId"])
        step_ok(controller.step(action="OpenObject", objectId=o["objectId"]), "OpenObject")
        if not get(controller, o["objectId"]).get("isOpen"):
            raise RuntimeError("isOpen False after OpenObject")

    def t_close():
        oid = state.get("open_id")
        if oid is None:
            raise RuntimeError("OpenObject check did not select an object")
        go_near(controller, oid)
        step_ok(controller.step(action="CloseObject", objectId=oid), "CloseObject")
        if get(controller, oid).get("isOpen"):
            raise RuntimeError("isOpen True after CloseObject")

    def pick_dirtyable(avoid_id):
        by_id = {x["objectId"]: x for x in objs(controller)}

        def in_garbage(x):
            return any(by_id.get(p) is not None and by_id[p]["objectType"] == "GarbageCan"
                       for p in (x.get("parentReceptacles") or []))
        cands = [x for x in sorted(by_id.values(), key=lambda x: x["objectId"])
                 if x.get("dirtyable") and x["objectId"] != avoid_id and not in_garbage(x)]
        pref = [x for x in cands if x["objectType"] in DIRTYABLE_TYPES]
        rest = [x for x in cands if x["objectType"] not in DIRTYABLE_TYPES]
        lst = pref + rest
        return lst[0] if lst else None

    def t_dirty():
        o = pick_dirtyable(None)
        if o is None:
            raise RuntimeError("no dirtyable object")
        state["dirty_id"] = o["objectId"]
        extra["DirtyObject"] = {"object": o["objectId"], "objectType": o["objectType"]}
        go_near(controller, o["objectId"])
        step_ok(controller.step(action="DirtyObject", objectId=o["objectId"]), "DirtyObject")
        if not get(controller, o["objectId"]).get("isDirty"):
            raise RuntimeError("isDirty False after DirtyObject")

    def t_faucet():
        oid = state.get("dirty_id")
        if oid is None:
            o = pick_dirtyable(None)
            if o is None:
                raise RuntimeError("no dirtyable object")
            oid = o["objectId"]
            go_near(controller, oid)
            step_ok(controller.step(action="DirtyObject", objectId=oid), "DirtyObject")
            state["dirty_id"] = oid
        extra["Faucet_cleans"] = {"object": oid, "objectType": get(controller, oid)["objectType"]}
        sink = find(controller, "SinkBasin")
        if sink is None:
            raise RuntimeError("no SinkBasin")
        # make sure the object is held, then put it in the sink
        if not get(controller, oid).get("isPickedUp"):
            go_near(controller, oid)
            step_ok(controller.step(action="PickupObject", objectId=oid), "PickupObject(dirty)")
        put_on(controller, oid, sink["objectId"])
        if not get(controller, oid).get("isDirty"):
            raise RuntimeError("object not dirty before faucet")
        faucets = [o for o in sorted(objs(controller), key=lambda x: x["objectId"])
                   if o["objectType"] == "Faucet"]
        if not faucets:
            raise RuntimeError("no Faucet")
        # prefer the faucet nearest to the sink basin
        def d(f):
            return sum((f["position"][k] - sink["position"][k]) ** 2 for k in "xyz")
        faucet = sorted(faucets, key=d)[0]
        go_near(controller, faucet["objectId"])
        step_ok(controller.step(action="ToggleObjectOn", objectId=faucet["objectId"]),
                "ToggleObjectOn(Faucet)")
        state["faucet_id"] = faucet["objectId"]
        if get(controller, oid).get("isDirty"):
            raise RuntimeError("isDirty still True after turning on Faucet (faucet does not clean)")
        # turn faucet back off, ignore failure
        controller.step(action="ToggleObjectOff", objectId=faucet["objectId"])

    def t_clean():
        o = pick_dirtyable(state.get("dirty_id")) or pick_dirtyable(None)
        if o is None:
            raise RuntimeError("no dirtyable object")
        oid = o["objectId"]
        extra["CleanObject"] = {"object": oid, "objectType": o["objectType"]}
        go_near(controller, oid)
        step_ok(controller.step(action="DirtyObject", objectId=oid), "DirtyObject")
        if not get(controller, oid).get("isDirty"):
            raise RuntimeError("isDirty False after DirtyObject")
        go_near(controller, oid)
        step_ok(controller.step(action="CleanObject", objectId=oid), "CleanObject")
        if get(controller, oid).get("isDirty"):
            raise RuntimeError("isDirty True after CleanObject")

    run_check(results, "PickupObject", t_pickup, extra)
    run_check(results, "PutObject_DiningTable", t_put("DiningTable", "PutObject_DiningTable"), extra)
    run_check(results, "PutObject_GarbageCan", t_put("GarbageCan", "PutObject_GarbageCan"), extra)
    run_check(results, "OpenObject", t_open, extra)
    run_check(results, "CloseObject", t_close, extra)
    run_check(results, "DirtyObject", t_dirty, extra)
    run_check(results, "Faucet_cleans", t_faucet, extra)
    run_check(results, "CleanObject", t_clean, extra)
    for k in CHECK_KEYS:
        results.setdefault(k, {"ok": False, "error": "not run"})
    return results


def house_has_needed(types):
    need = {"DiningTable", "GarbageCan", "SinkBasin", "Faucet"}
    return need.issubset(types) and any(t in types for t in PICKUP_TYPES)


def main():
    parser = argparse.ArgumentParser(description="Probe ProcTHOR object types and behaviours")
    parser.add_argument("--n-houses", type=int, default=50)
    parser.add_argument("--split", type=str, default="train")
    parser.add_argument("--out", type=str, default="result/probe")
    args = parser.parse_args()

    import prior
    from ai2thor.controller import Controller
    from ai2thor.platform import CloudRendering

    os.makedirs(args.out, exist_ok=True)
    fixtures = os.path.join("tests", "fixtures")
    os.makedirs(fixtures, exist_ok=True)

    dataset = prior.load_dataset("procthor-10k")
    split = dataset[args.split]
    n = min(args.n_houses, len(split))

    object_types = {}
    sample_house_ids = []
    per_house_types = []
    controller = None
    fixture_written = False
    checks = None
    check_house_idx = None

    try:
        for i in range(n):
            house = split[i]
            try:
                if controller is None:
                    controller = Controller(scene=house, platform=CloudRendering)
                else:
                    controller.reset(scene=house)
                event = controller.last_event
                types = sorted({o["objectType"] for o in event.metadata["objects"]})
            except Exception as e:  # noqa: BLE001
                print("house %d failed to load: %s" % (i, e))
                per_house_types.append(None)
                continue
            per_house_types.append(set(types))
            sample_house_ids.append(i)
            for t in types:
                object_types[t] = object_types.get(t, 0) + 1

            if not fixture_written:
                with open(os.path.join(fixtures, "procthor_house_sample.json"), "w") as f:
                    json.dump(house, f, indent=1, default=str)
                with open(os.path.join(fixtures, "procthor_metadata_sample.json"), "w") as f:
                    json.dump(event.metadata, f, indent=1, default=str)
                fixture_written = True

            if checks is None and house_has_needed(set(types)):
                check_house_idx = i
                print("running behaviour checks on house %d" % i)
                try:
                    checks = run_checks(controller)
                except Exception as e:  # noqa: BLE001
                    checks = {k: {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
                              for k in CHECK_KEYS}
                # restore a clean state for later houses
                continue
            print("house %d: %d object types" % (i, len(types)))
    finally:
        if controller is not None:
            try:
                controller.stop()
            except Exception:  # noqa: BLE001
                pass

    if checks is None:
        checks = {k: {"ok": False, "error": "no house with needed objects found"} for k in CHECK_KEYS}

    needed_present = {t: object_types.get(t, 0) for t in NEEDED_TYPES}
    out = {
        "object_types": object_types,
        "needed_type_counts": needed_present,
        "n_houses": n,
        "split": args.split,
        "check_house_index": check_house_idx,
        "checks": checks,
        "sample_house_ids": sample_house_ids,
    }
    path = os.path.join(args.out, "probe.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=2, sort_keys=True)
    print("wrote %s" % path)
    for k in CHECK_KEYS:
        print("%-24s %s %s" % (k, "OK  " if checks[k]["ok"] else "FAIL", checks[k]["error"]))
    missing = [t for t, c in needed_present.items() if c == 0]
    if missing:
        print("MISSING object types: %s" % ", ".join(missing))


if __name__ == "__main__":
    main()
