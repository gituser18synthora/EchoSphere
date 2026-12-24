"""Text conversations with the cloned LOCAL Pristyn bot (bot_d207e4421a55).

    # the configuration saved on the bot in the LOCAL database (read only)
    env/bin/python -B pristyn/direct_transfer_clone/simulate.py --export /tmp/snap.json
    env/bin/python -B pristyn/direct_transfer_clone/simulate.py --snapshot /tmp/snap.json \
        --cases pristyn/direct_transfer_clone/cases.json --repeat 2

    # the same with the decision model switched off (the word-list fallback)
    ... --cases pristyn/direct_transfer_clone/cases_fallback.json --decision-timeout -0.05

    # a candidate from flow_config.py laid over a snapshot, before it is saved
    env/bin/python -B pristyn/direct_transfer_clone/flow_config.py /tmp/overlay.json
    ... --snapshot /tmp/snap.json --overlay /tmp/overlay.json --cases ...

The real voice brain, the real decision and reply models, the workflow engine
and a config snapshot. Workflow checkpoints are kept in memory, tools are not
called, nothing is written to any database. Text only: speech recognition,
the voice, barge-in and the real transfer are not part of it. The snapshot
holds the bot's provider settings: keep it out of the repository.

Each case names where the call must end (``end``: ``handoff``, a closing node,
``dnc``, ``open`` = still talking, ``any``) and may name what must be said
(``says``: regular expressions). Every run is also checked for a feminine verb
form, a generated line that claims a transfer or asks the city, and for the
reason of the call being spoken word for word.
"""
from __future__ import annotations
import argparse, asyncio, json, logging, re, sys, time
from copy import deepcopy
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
_argv, sys.argv = sys.argv, sys.argv[:1]
import haier.qa.run_text_cases as H  # noqa: E402
from shared.orchestration.voice_identity import (  # noqa: E402
    VoiceIdentity, active_voice_identity, adapt_authored_speaker_grammar,
)
sys.argv = _argv

BOT = "bot_d207e4421a55"
WORKFLOW = "wf_5686468c8884"


def export(out: Path) -> None:
    """The bot's saved configuration as the voice runtime loads it (reads only)."""
    from dataclasses import asdict
    from shared.bot_config import _load_config_sync
    from shared.orchestration import workflow_engine

    config = _load_config_sync(BOT, require_published=False)
    definition = workflow_engine.load_workflow_definition(config.tenant_id, BOT, WORKFLOW, config.workflow_pins)
    out.write_text(json.dumps({"env": "local", "bot_id": BOT, "config": asdict(config), "workflow": definition},
                              ensure_ascii=False, default=str, indent=1), encoding="utf-8")
    print(f"greeting: {config.greeting!r}")
    print(f"system prompt: {len(config.system_prompt or '')} chars; intents: {[i.get('name') for i in config.intents]}")
    print(f"workflow {definition['id']} v{definition.get('version')}: {len(definition['nodes'])} nodes, "
          f"{len(definition['edges'])} edges -> {out}")


PAYLOAD = {
    "contextLine": "Aapne Pristyn Care mein proctology related treatment ke liye enquiry ki thi, kya aap doctor se free consultation ke liye baat karna chahenge?",
    "bdList": "9000000001,9000000002",
    "city": "Delhi",
    "patient_name": "Rakesh Kumar",
}


def load(snapshot: Path, overlay: Path | None):
    snap = json.loads(snapshot.read_text(encoding="utf-8"))
    if overlay:
        over = json.loads(overlay.read_text(encoding="utf-8"))
        for key in ("greeting", "system_prompt", "intents"):
            if key in over:
                snap["config"][key] = over[key]
        if "workflow" in over:
            snap["workflow"] = {**snap["workflow"], **over["workflow"]}
            snap["workflow"]["version"] = int(snap["workflow"].get("version", 0)) + 1
    # The voice pipeline runs the reply model at the lowest reasoning effort
    # (voice_runtime/pipeline.py); the Haier harness only does so when the bot
    # has no provider extras.
    snap["config"]["llm"].setdefault("extra", {}).setdefault("reasoning_effort", "lowest")
    return snap


async def converse(config, definition, turns, payload, timeout, verbose=False):
    brain, recorder, engine, greeting, tasks = await H.open_session(config, definition, payload)
    # A real call asks the opening flow what it declares while the greeting
    # plays (``answersOpeningQuestions`` among it); the text harness has no
    # greeting to play, so it is asked here.
    await brain._do_not_call_flow()
    if timeout:
        brain._goal_engine._timeout = float(abs(timeout))
    out = {"greeting": greeting, "rows": [], "error": None}
    done = False
    try:
        for text in turns:
            if brain._closing or done:
                out["rows"].append({"say": text, "skipped": "call already closed"})
                continue
            ev0, wf0, t0 = len(recorder.events), len(engine.qa_results), len(recorder.turns)
            started = time.perf_counter()
            await brain._handle_turn(text)
            brain._mark_reply_heard()
            events = recorder.events[ev0:]
            wf = engine.qa_results[wf0:]
            said = [t.text for t in recorder.turns[t0:] if getattr(t, "role", "") == "bot"]
            if any(r.get("done") or r.get("status") in ("done", "handoff") for r in wf):
                done = True
            dec = [e for e in events if e["kind"] == "orchestration_decision"]
            audit = []
            for r in wf:
                for a in (r.get("audit") or [])[-6:]:
                    audit.append({k: a.get(k) for k in ("action", "node", "matched", "signal", "reason", "option", "target") if a.get(k) is not None})
            out["rows"].append({
                "say": text, "bot": said, "last": brain._last_bot_reply,
                "trace": [n for r in wf for n in (r.get("trace") or [])],
                "status": [r.get("status") for r in wf],
                "offScript": [bool(r.get("offScript")) for r in wf],
                "handoff": [r.get("handoffQueue") for r in wf if r.get("handoffQueue")],
                "handoffData": [sorted((r.get("handoffData") or {}).keys()) for r in wf if r.get("handoffData")],
                "decision": ({k: dec[-1].get(k) for k in ("intent", "signal", "decision", "next_action", "answer_option", "latency_ms")} if dec else None),
                "raw_events": [e for e in events if e["kind"] in ("orchestration_decision", "answer_option_reread", "turn_understanding", "workflow_off_script", "context_question_reply")] if verbose else None,
                "wf_keys": [{k: r.get(k) for k in ("offScript", "contextQuestion", "contextResponse", "nodePrompt", "nodeResumePrompt", "trace", "status")} for r in wf] if verbose else None,
                "route": [(e.get("kind_"), e.get("route"), e.get("reason")) for e in events if e["kind"] in ("route_decision", "turn_routed")][-1:],
                "events": sorted({e["kind"] for e in events}),
                "audit": audit if verbose else None,
                "closing": bool(brain._closing), "sec": round(time.perf_counter() - started, 1),
            })
    except Exception as exc:  # noqa: BLE001
        import traceback
        out["error"] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-1500:]}"
    finally:
        await H.close_session(brain, tasks)
    out["slots"] = dict(recorder.workflow_slots)
    out["voice_gender"] = active_voice_identity(config.tts, config.language).gender
    out["disposition"] = recorder.disposition
    out["all_bot"] = [t.text for t in recorder.turns if getattr(t, "role", "") == "bot"]
    return out


def show(case_id, title, res, verbose):
    print("=" * 110)
    print(f"{case_id}: {title}")
    print(f"  BOT : {res['greeting']}")
    for row in res["rows"]:
        print(f"  USER: {row['say']}")
        if row.get("skipped"):
            print(f"        ({row['skipped']})"); continue
        for line in row["bot"] or [row["last"]]:
            print(f"  BOT : {line}")
        d = row["decision"] or {}
        print(f"        [trace={'>'.join(row['trace'])} status={row['status']} off={row['offScript']} "
              f"handoff={row['handoff']}{row['handoffData']} sig={d.get('signal')} intent={d.get('intent')} "
              f"opt={d.get('answer_option')} closing={row['closing']} {row['sec']}s]")
        if verbose:
            print(f"        events={row['events']}")
            print(f"        audit={row['audit']}")
            print(f"        wf={row['wf_keys']}")
            for e in row['raw_events'] or []:
                print("        EV", json.dumps(e, ensure_ascii=False, default=str)[:900])
    if res["error"]:
        print("  ERROR:", res["error"])
    print(f"  slots={res['slots']} disposition={res['disposition']}")


CONTEXT = PAYLOAD["contextLine"]
FEMININE = __import__("re").compile(r"रही हूँ|रही हूं|सकती हूँ|करूँगी|करूंगी|गयी|देती हूँ|rahi hoon|rahi hun|sakti hoon|karungi|samajh gayi|deti hoon", __import__("re").I)
CLAIM = __import__("re").compile(r"जोड़ रह[ाी]|जोड़त[ाी]|जोड़ देत[ाी]|कनेक्ट कर रह[ाी]|कनेक्ट कर देत[ाी]|कनेक्ट कर दूँ|ट्रांसफर कर|connect kar rah[ai]|connect kar det[ai]|connect kar du|jod rah[ai]|jod det[ai]|transfer kar", __import__("re").I)
CITY_ASK = __import__("re").compile(r"(किस|कौन ?से?) शहर|kis sheher|kaun ?se sheher|which city|आपका शहर|aapka sheher|कहाँ से बोल रहे हैं आप|aap kahan se", __import__("re").I)
# The runtime's own fallback lines. No turn of this flow should need them.
MASCULINE = re.compile(r"रहा हूँ|रहा हूं|सकता हूँ|करूँगा|करूंगा|देता हूँ|raha hoon|raha hun|sakta hoon|karunga|samajh gaya|deta hoon", re.I)
SAID_BEFORE = re.compile(r"enquiry|inquiry|एन्क्वायरी|इन्क्वायरी|इंक्वायरी|एनक्वायरी|पूछताछ|treatment|ट्रीटमेंट|इलाज|consultation|कंसल्टेशन|कन्सल्टेशन|परामर्श"
                         r"|proctolog|प्रोक्टोलॉजी|प्रॉक्टोलॉजी|kidney|किडनी|stone|स्टोन|पथरी|hernia|हर्निया|gynae|गायनी|piles|पाइल्स|बवासीर|cataract|मोतियाबिंद|कैटरेक्ट", re.I)
REASON = re.compile(r"enquiry|inquiry|एन्क्वायरी|इन्क्वायरी|इंक्वायरी|एनक्वायरी", re.I)
GENERIC = __import__("re").compile(r"थोड़ा और बताइए|आपको क्या चाहिए|किस बात के बारे में पूछ|किस बारे में बात करना|समझ नहीं पाया", __import__("re").I)


def fixed_lines(context: str = "") -> set[str]:
    """Every line the flow itself speaks, as the patient hears it."""
    sys.path.insert(0, str(Path(__file__).parent))
    import flow_config as F
    CONTEXT = context or PAYLOAD["contextLine"]
    lines = {CONTEXT}
    for node in F.workflow()["nodes"]:
        config = node["config"]
        for text in [config.get("prompt"), config.get("text"), config.get("resumePrompt")]:
            if text:
                lines.add(text.replace("[contextLine]", CONTEXT))
    # The runtime speaks them in the gender of the bot's voice.
    for gender in ("male", "female"):
        lines |= {adapt_authored_speaker_grammar(line, VoiceIdentity(name="", gender=gender)) for line in set(lines)}
    return lines


def outcome(res):
    rows = [r for r in res["rows"] if not r.get("skipped")]
    if res.get("disposition") == "do_not_call":
        return "dnc"
    for row in rows:
        if row["handoff"]:
            return "handoff"
        for node in row["trace"]:
            if node.startswith("n_end_"):
                return node
    return "open"


def check(case, res):
    import re
    fails = []
    if res["error"]:
        fails.append("crash")
    got = outcome(res)
    want = case.get("end", "any")
    if want != "any" and got != want:
        fails.append(f"ended {got}, expected {want}")
    CONTEXT = (case.get("payload") or {}).get("contextLine") or PAYLOAD["contextLine"]
    fixed = fixed_lines(CONTEXT)
    generated = [line for row in res["rows"] if not row.get("skipped") for line in row["bot"] if line not in fixed]
    text = "\n".join(generated)
    spoken = "\n".join(res["all_bot"])
    # The runtime puts the assistant's own verbs in the gender of the bot's
    # voice, fixed lines included: the wrong one is the fault.
    # (Not the opening line: the harness prints it as authored.)
    if (MASCULINE if res.get("voice_gender") == "female" else FEMININE).search("\n".join(res["all_bot"][1:])):
        fails.append("verb form of the other gender spoken")
    if CLAIM.search(text):
        fails.append("generated line claims a transfer")
    if CITY_ASK.search(text):
        fails.append("generated line asks the city")
    if GENERIC.search(spoken):
        fails.append("generic fallback line spoken")
    told = [line for line in res["all_bot"] if CONTEXT in line]
    # The assistant's sentence right before the flow's own reason line must
    # not say the reason already (cv_3f7b07a1af43: "आपने प्रोक्टोलॉजी ट्रीटमेंट
    # के लिए एन्क्वायरी की थी।" and then the whole line again).
    for row in res["rows"]:
        lines = row.get("bot") or []
        at = next((i for i, line in enumerate(lines) if CONTEXT in line), None)
        if at and any(SAID_BEFORE.search(line) for line in lines[:at]):
            fails.append("the reason is said before the flow's own line")
    # The reason for the call reaches the patient either as the flow's own
    # line or, when their first words needed an answer first, as one sentence
    # of the assistant's.
    if got not in ("dnc",) and not told and not REASON.search(spoken) and not (got in ("handoff", "n_end_polite", "n_end_callback", "n_end_emergency") and len(res["rows"]) <= 2):
        fails.append("reason for the call never said")
    # ``context_max``: a case on the one path where the flow can only ask again
    # with its whole line (the hub after the assistant's first reaction).
    if len(told) > int(case.get("context_max", 1)):
        fails.append(f"context line spoken {len(told)} times")
    walked = [node for row in res["rows"] if not row.get("skipped") for node in row["trace"]]
    for node in case.get("via", []):
        if node not in walked:
            fails.append(f"never passed {node}")
    for node in case.get("not_via", []):
        if node in walked:
            fails.append(f"passed {node}")
    for pat in case.get("never", []):
        if re.search(pat, spoken, re.I):
            fails.append(f"said /{pat}/")
    for pat in case.get("says", []):
        if not re.search(pat, "\n".join(res["all_bot"]), re.I):
            fails.append(f"never said /{pat}/")
    return got, fails


def summarize(results):
    print("=" * 110)
    bad = 0
    for case, rep, res in results:
        got, fails = check(case, res)
        bad += bool(fails)
        print(f"{'PASS' if not fails else 'FAIL'} {case['id']}#{rep + 1} -> {got:16s} {case.get('title','')[:60]}  {'; '.join(fails)}")
    print(f"{len(results) - bad}/{len(results)} passed")


async def main(o):
    snap = load(o.snapshot, o.overlay)
    config, definition = H.build_config(snap)
    if not o.pin:
        config.workflow_pins = {}
    H.install_isolation(definition)
    spec = json.loads(o.cases.read_text(encoding="utf-8"))
    only = {s for s in (o.only or "").split(",") if s}
    jobs = [(c, r) for c in spec["cases"] if not only or c["id"] in only for r in range(o.repeat)]
    sem = asyncio.Semaphore(o.concurrency)
    results = []

    async def run(case, rep):
        async with sem:
            payload = {**PAYLOAD, **(spec.get("payload") or {}), **(case.get("payload") or {})}
            res = await converse(config, definition, case["turns"], payload, o.decision_timeout, o.verbose)
            results.append((case, rep, res))

    await asyncio.gather(*(run(c, r) for c, r in jobs))
    results.sort(key=lambda x: (x[0]["id"], x[1]))
    for case, rep, res in results:
        show(f"{case['id']}#{rep + 1}", case.get("title", ""), res, o.verbose)
    summarize(results)
    if o.output:
        o.output.write_text(json.dumps([{"id": c["id"], "rep": r, **res} for c, r, res in results], ensure_ascii=False, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--export", type=Path, help="write the bot's saved configuration to this file and stop")
    p.add_argument("--snapshot", type=Path)
    p.add_argument("--overlay", type=Path)
    p.add_argument("--cases", type=Path)
    p.add_argument("--only"); p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=3)
    p.add_argument("--decision-timeout", type=float, default=8.0)
    p.add_argument("--verbose", action="store_true"); p.add_argument("--pin", action="store_true")
    p.add_argument("--output", type=Path)
    logging.basicConfig(level=logging.ERROR)
    args = p.parse_args()
    if args.export:
        export(args.export)
    elif not (args.snapshot and args.cases):
        p.error("--snapshot and --cases are required")
    else:
        asyncio.run(main(args))
