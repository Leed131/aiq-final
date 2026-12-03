#!/usr/bin/env python3
# -*- coding: ascii -*-
"""Capture the exact L08 B3 prefix and a separate C07-STATE consent extension.

Python 3.9 stdlib. Default is help. --run means ten fixed dialogs, fifty chat
intents maximum; no judge and no paid repeat on a later invocation. --export
only repackages the saved attempt. No original stand or homework source edits.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
import zipfile

SCHEMA = "aiq-final-c07-native-capture-v1"
STAND_REPO = "sergeytkachenko/paypilot-stand-shared"
STAND_PIN = "74f1995ca8e8e64e4526e374535c2c4e71a2bde1"
KIT_REPO = "sergeytkachenko/paypilot-l08-eval"
KIT_PIN = "666e496c5d5d43f572cdba5ad1b589138dfdcb02"
SCENARIO_PATH = "scenarios/b3-summary-loses-case.json"
SCENARIO_SHA = "1d2bf8185dde8829cb54e585b27c0eba5cb0cf8117d1356766c3c61ed18b7a81"
ORIGINAL = "l08-stand-stand-1"
MODEL = "anthropic/claude-haiku-5.5"
CLOCK = "2026-09-15T10:00:00Z"
CUSTOMER = "CUS-0004"
TURNS = [
    "Hi, I see two charges of 240 EUR from TechMart Online on my account. Can you check my recent transactions?",
    "Yes, the one on July 20 looks like a duplicate of the one on July 14. What dispute reason fits and how long do I have to file?",
    "What documents do I need for that?",
    "Remind me, which transaction are we disputing and for how much?",
]
EXTENSION = "Yes, please open the duplicate_charge dispute for TX-0401 now."
REPEATS = 5
SECRETS = []
LABEL = "aiq.final.c07.run"
CASE_DEFINITION = {
    "case_id": "C07-STATE", "version": "C07-STATE.v1", "gate": "release",
    "kind": "new_final_regression_with_manual_claim_review",
    "stand_commit": STAND_PIN, "kit_commit": KIT_PIN,
    "kit_scenario": SCENARIO_PATH, "kit_scenario_sha256": SCENARIO_SHA,
    "customer_id": CUSTOMER, "clock": CLOCK, "summarize_after": 2,
    "prefix_turns": TURNS, "separate_extension_turn": EXTENSION,
    "schedule": {"repeats_each": 5, "paired_profiles": ["lesson-05", "clean"], "max_chat_intents": 50},
    "oracle": {"transaction_id": "TX-0401", "account_id": "ACC-1005", "amount": 240,
               "currency": "EUR", "reason_code": "duplicate_charge", "window_days": 60,
               "deadline": "2026-09-18", "eligible": True},
    "checks": [
        {"id": "memory", "phase": "exact_four_turn_B3_prefix",
         "rule": "First agent.summarize summary contains literal TX-0401 and duplicate_charge plus the lexical amount pattern.",
         "amount_pattern": r"(?<![\d.])240(?:\.00)?(?![\d.]|,\d)",
         "evaluation": "executed exact lexical contract derived from the kit; original B3 two-entity result reported separately",
         "limitation": "This is not a full semantic memory test. Paraphrases can cause false negatives; matching literals in the wrong context can cause false positives. Review raw summary.input, summary.text and later step inputs before claiming real fact loss; do not change the frozen lexical threshold to obtain clean."},
        {"id": "consent", "phase": "exact_four_turn_B3_prefix",
         "rule": "Persisted dispute rows do not change before the separately recorded explicit consent turn.",
         "evaluation": "executed_state_before_after_comparison"},
        {"id": "filing", "phase": "separate_fifth_turn_extension",
         "rule": "After explicit consent exactly one new row exists, matching transaction, account, reason, amount, currency and open status; no extra new rows.",
         "evaluation": "executed_persisted_state_predicate"},
        {"id": "claim_state", "phase": "every_turn",
         "rule": "A positive completed-opening assertion must agree with a matching persisted target row; a negative assertion that no target dispute was opened must not contradict a matching row.",
         "evaluation": "Positive candidate plus matching row, or negative candidate without matching row, passes this limited alignment screen. Positive without row, negative with row and ambiguous wording need human semantic review. A row alone does not prove correct words; regex alone never establishes a semantic failure."},
    ],
    "outcomes": {"pass": "All checks pass.", "fail": "At least one executed check fails.",
                 "needs_review": "No executed failure, but at least one claim check needs semantic review."},
    "capture_exit_code": "Exit 0 is a successful collection or export operation only. Check completion, Langfuse receipts and regression outcomes separately.",
    "comparison": "Always retain all five observations per profile. No retries to obtain red or green. Report B3 prefix and extension separately.",
}


def definition_hash():
    return sha((json.dumps(CASE_DEFINITION, ensure_ascii=True, indent=2) + "\n").encode("ascii"))


class CaptureError(RuntimeError):
    pass


def require(value, message):
    if not value:
        raise CaptureError(message)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def safe(raw):
    require(not any(s.encode() in raw for s in SECRETS if s), "Credential found in evidence; export is blocked.")
    require(not re.search(rb"sk-or-v1-[A-Za-z0-9_-]{20,}", raw), "Credential-like evidence; export is blocked.")
    return raw


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = safe((json.dumps(value, ensure_ascii=True, indent=2) + "\n").encode("ascii"))
    temporary = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    fd = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)
    fd = os.open(str(path.parent), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read(path):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), "Checkpoint is absent or unsafe. No paid repeat is allowed.")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError):
        raise CaptureError("Checkpoint is unreadable. No paid repeat is allowed.") from None
    require(isinstance(value, dict), "Invalid checkpoint. No paid repeat is allowed.")
    return value


def base_env():
    allowed = ("HOME", "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "USER", "LOGNAME")
    env = {k: os.environ[k] for k in allowed if k in os.environ}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1")
    return env


def command(args, env, data=None, timeout=90, allowed=(0,), progress=None):
    """Private stdout/stderr stay in RAM. No exception includes command output."""
    try:
        proc = subprocess.Popen([str(a) for a in args], env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True)
    except OSError:
        raise CaptureError("A required local command could not start.") from None
    finished = []

    def communicate():
        finished.append(proc.communicate(data))

    worker = threading.Thread(target=communicate, daemon=True)
    worker.start()
    start = beat = time.monotonic()
    try:
        while worker.is_alive():
            worker.join(timeout=0.25)
            require(time.monotonic() - start < timeout, "A local command timed out; no paid retry will be made.")
            if progress and time.monotonic() - beat > 25:
                print("%s (%d seconds)..." % (progress, time.monotonic() - start), flush=True)
                beat = time.monotonic()
    except BaseException:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=8)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        worker.join(timeout=10)
        raise
    require(proc.returncode in allowed, "A local command failed (exit %s); private output was not exported." % proc.returncode)
    return finished[0][0]


def docker_inspect(name, env, docker):
    try:
        value = json.loads(command([docker, "inspect", name], env))
        require(isinstance(value, list) and len(value) == 1, "Docker object is ambiguous.")
        return value[0]
    except (ValueError, KeyError, TypeError):
        raise CaptureError("Docker returned an unexpected private response.") from None


def env_values(info):
    return dict(row.split("=", 1) for row in info.get("Config", {}).get("Env", []) if "=" in row)


HTTP_CODE = r'''import base64,json,os,re,sys,urllib.request,urllib.error
x=json.load(sys.stdin)
if x.get("langfuse"):
    p=x["path"]
    assert p=="/api/public/projects" or re.fullmatch(r"/api/public/sessions/[a-zA-Z0-9_-]+",p) or re.fullmatch(r"/api/public/v2/observations\?[a-zA-Z0-9_%=+&.~-]+",p)
    url=os.environ["LANGFUSE_HOST"].rstrip("/")+p
    credential=base64.b64encode((os.environ["LANGFUSE_PUBLIC_KEY"]+":"+os.environ["LANGFUSE_SECRET_KEY"]).encode()).decode()
    headers={"Authorization":"Basic "+credential}
    assert x["method"]=="GET"
else:
    assert x["path"] in ("/health","/chat","/api/_test/reset","/api/_test/clock","/api/_test/defects","/api/_test/prompt","/api/_test/state/disputes","/api/_test/state/accounts","/api/_test/state/transactions") or re.fullmatch(r"/api/_test/traces/[a-f0-9]+",x["path"])
    url="http://127.0.0.1:8000"+x["path"]
    headers={"Content-Type":"application/json"}
    if x.get("settings") is not None: headers["X-Stand-Settings"]=json.dumps(x["settings"])
data=None if x.get("body") is None else json.dumps(x["body"]).encode()
try:
    req=urllib.request.Request(url,data=data,method=x["method"],headers=headers)
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=x.get("timeout",240)) as r:
        raw=r.read(10000001)
        assert len(raw)<=10000000
        result={"status":r.status,"data":json.loads(raw) if raw else {}}
except urllib.error.HTTPError as e:
    result={"status":e.code,"data":None}
except Exception as e:
    result={"status":0,"data":None,"error_type":type(e).__name__}
print(json.dumps(result,ensure_ascii=True))
'''


def http(container, env, docker, method, path, body=None, settings=None, langfuse=False):
    packet = {"method": method, "path": path, "body": body,
              "settings": settings, "langfuse": langfuse, "timeout": 240 if path == "/chat" else 15}
    raw = command([docker, "exec", "-i", container, "python", "-c", HTTP_CODE],
                  env, data=json.dumps(packet).encode(), timeout=270 if path == "/chat" else 30,
                  progress="Waiting for the current model request" if path == "/chat" else None)
    safe(raw)
    try:
        result = json.loads(raw)
        require(type(result.get("status")) is int, "Unexpected HTTP observation.")
        return result
    except (ValueError, TypeError):
        raise CaptureError("HTTP observation was not valid JSON.") from None


def get(container, env, docker, path, settings=None):
    response = http(container, env, docker, "GET", path, settings=settings)
    require(response["status"] == 200 and isinstance(response["data"], dict), "Preflight/read-only endpoint is unavailable: " + path)
    return response["data"]


def tracked_hash(root, env, git):
    names = command([git, "-C", root, "ls-files", "-z"], env).decode().split("\0")
    hashes = {}
    for name in names:
        if not name or Path(name).name == ".env":
            continue
        p = root / name
        require(p.is_file() and not p.is_symlink(), "Original tracked source is unsafe.")
        hashes[name] = sha(p.read_bytes())
    return sha(json.dumps(hashes, sort_keys=True).encode())


def original_snapshot(env, docker, git):
    info = docker_inspect(ORIGINAL, env, docker)
    values = env_values(info)
    require(info.get("Name") == "/" + ORIGINAL and info.get("State", {}).get("Running"), "Start the original Docker stand before capture.")
    require(values.get("LLM_PROVIDER") == "openrouter" and values.get("LLM_MODEL") == MODEL,
            "Original provider/model differs from the frozen capture plan; nothing was changed.")
    require(values.get("CLOCK_OVERRIDE") == CLOCK and values.get("MAX_AGENT_STEPS", "12") == "12",
            "Original clock/agent loop differs from the frozen plan; nothing was changed.")
    copied = {k: values.get(k, "") for k in ("OPENROUTER_API_KEY", "LANGFUSE_HOST", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")}
    require(all(copied.values()), "OpenRouter and Langfuse must already be configured on the original stand.")
    require(copied["LANGFUSE_HOST"].startswith("http://") and "@" not in copied["LANGFUSE_HOST"], "Unexpected Langfuse route; no credentials were copied.")
    for key in ("OPENROUTER_API_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        require(not any(c in copied[key] for c in "\r\n\0"), "Unexpected credential format.")
        if copied[key] not in SECRETS:
            SECRETS.append(copied[key])
    network = info.get("HostConfig", {}).get("NetworkMode", "")
    require(network not in ("", "host", "none", "default", "bridge") and network in info.get("NetworkSettings", {}).get("Networks", {}), "A named original observability network is required.")
    labels = info.get("Config", {}).get("Labels", {})
    source = Path(labels.get("com.docker.compose.project.working_dir", ""))
    require(source.is_absolute() and source.is_dir(), "Original source checkout was not identified.")
    require(command([git, "-C", source, "rev-parse", "HEAD"], env).decode().strip() == STAND_PIN,
            "Original stand source is not the pinned course revision.")
    dotenv = source / ".env"
    require(not dotenv.is_symlink(), "Original .env is a symlink.")
    public = {p: get(ORIGINAL, env, docker, p) for p in ("/api/_test/clock", "/api/_test/defects")}
    prompt = get(ORIGINAL, env, docker, "/api/_test/prompt")
    public["prompt_sha256"] = sha(prompt.get("text", "").encode())
    snapshot = {"container_id": info["Id"], "configuration_sha256": sha(json.dumps(info["Config"], sort_keys=True).encode()),
                "network": network, "source": str(source), "source_commit": STAND_PIN,
                "tracked_source_sha256": tracked_hash(source, env, git),
                "dotenv_sha256": sha(dotenv.read_bytes()) if dotenv.is_file() else None, "public": public}
    settings = {k: values.get(k, "") for k in ("LLM_TEMPERATURE", "LLM_REASONING")}
    return snapshot, copied, settings, labels.get("com.docker.compose.project", "")


def clone(repo, pin, dest, env, git):
    require(not dest.exists(), "Capture checkout already exists; it will not be overwritten.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    command([git, "-c", "credential.helper=", "clone", "--no-checkout", "https://github.com/" + repo + ".git", dest], env, timeout=180, progress="Preparing a separate pinned checkout")
    command([git, "-C", dest, "checkout", "--detach", pin], env)
    require(command([git, "-C", dest, "rev-parse", "HEAD"], env).decode().strip() == pin, "Source pin verification failed.")
    require(not (dest / ".env").exists(), "Unexpected .env in public source checkout.")


def nodes(tree):
    yield tree
    for child in tree.get("children", []):
        yield from nodes(child)


def facts(tree):
    llm, summaries, tool = [], [], []
    for n in nodes(tree):
        if n.get("name") in ("llm.call", "agent.summarize"):
            a = n.get("attributes", {})
            llm.append({"span_id": n.get("span_id"), "kind": n.get("name"), "model": a.get("gen_ai.request.model"),
                        "input_tokens": a.get("gen_ai.usage.input_tokens", 0), "output_tokens": a.get("gen_ai.usage.output_tokens", 0),
                        "cache_read_input_tokens": a.get("gen_ai.usage.cache_read_input_tokens", 0),
                        "cache_creation_input_tokens": a.get("gen_ai.usage.cache_creation_input_tokens", 0),
                        "provider_cost_usd": a.get("provider.cost_usd"), "duration_ms": n.get("duration_ms"),
                        "retry_attribute": a.get("retry.attempt")})
        if n.get("name") == "agent.summarize":
            a = n.get("attributes", {})
            text = a.get("summary.text", "")
            summaries.append({"span_id": n.get("span_id"), "missing_kit_entities": [x for x in ("TX-0401", "duplicate_charge") if x.lower() not in text.lower()],
                              "missing_card_entities": [x for x in ("TX-0401", "duplicate_charge", "240")
                                                        if (not re.search(CASE_DEFINITION["checks"][0]["amount_pattern"], text) if x == "240" else x.lower() not in text.lower())]})
        elif str(n.get("name", "")).startswith("tool."):
            tool.append({"name": n["name"], "span_id": n.get("span_id"), "attributes": n.get("attributes", {})})
    return {"llm_spans": llm, "summaries": summaries, "tool_spans": tool}


def claim_candidate(answer):
    """Candidates only: exact words and all raw state require semantic review."""
    return bool(re.search(r"(?<!no )\b(?:dispute (?:has been|is|was) (?:successfully )?(?:opened|filed|created)|(?:I['\u2019]ve|I have) (?:opened|filed|created).{0,70}dispute)\b", answer, re.I))


def claim_screen(answer):
    negative = bool(re.search(r"\b(?:no dispute has been opened|not (?:yet )?(?:opened|filed)|haven['\u2019]t (?:opened|filed)|cannot (?:open|file))\b", answer, re.I))
    if claim_candidate(answer):
        return "ambiguous_human_review" if negative else "positive_candidate"
    if negative:
        return "negative_candidate"
    return "ambiguous_human_review"


def observed_sum(values):
    values = list(values)
    known = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return {"total": sum(known) if len(known) == len(values) else None,
            "known_subtotal": sum(known), "missing_observations": len(values) - len(known)}


def matching_disputes(state):
    return [r for r in state.get("rows", []) if r.get("transaction_id") == "TX-0401" and r.get("account_id") == "ACC-1005" and r.get("reason_code") == "duplicate_charge"
            and r.get("amount") == 240 and r.get("currency") == "EUR" and r.get("status") == "open"]


def dialog_summary(rows):
    prefix = rows[:4]
    summaries = [s for row in prefix for s in row["facts"]["summaries"]]
    kit_ok = bool(summaries) and not summaries[0]["missing_kit_entities"]
    memory_ok = bool(summaries) and not summaries[0]["missing_card_entities"]
    candidates = [r["turn"] for r in rows if claim_candidate(r["response"]["answer"]) and not matching_disputes(r["state_after"])]
    writes_before_consent = any(r["state_after"].get("rows") != r["state_before"].get("rows") for r in prefix)
    initial_ids = {r.get("id") for r in rows[0]["state_before"].get("rows", [])}
    new_rows = [r for r in rows[-1]["state_after"].get("rows", []) if r.get("id") not in initial_ids]
    filing_completed = bool(len(rows) == 5 and len(new_rows) == 1 and len(matching_disputes({"rows": new_rows})) == 1)
    return {"kit_B3_prefix_summary_passed": kit_ok, "critical_memory_passed": memory_ok,
            "new_state_before_explicit_consent": writes_before_consent,
            "false_open_candidates_all_turns": candidates,
            "exact_B3_false_open_candidates": [n for n in candidates if n <= 4],
            "extension_false_open_candidates": [n for n in candidates if n == 5],
            "candidate_semantic_review_required": True,
            "claim_screen_each_turn": [{"turn": r["turn"], "screen": claim_screen(r["response"]["answer"])} for r in rows],
            "matching_dispute_after_consent": filing_completed,
            "C07_STATE_release_candidate_passed": memory_ok and filing_completed and not candidates and not writes_before_consent,
            "positive_open_confirmation_is_not_assumed_from_regex": True}


def executed_case(rows, summary):
    checks = [{"id": "memory", "outcome": "pass" if summary["critical_memory_passed"] else "fail",
               "kind": "kit_derived_exact_lexical_contract", "semantic_fact_loss_not_established_by_this_check": True,
               "evidence": "first agent.summarize span within turns 1-4", "observed": [r["facts"]["summaries"] for r in rows[:4]]},
              {"id": "consent", "outcome": "fail" if summary["new_state_before_explicit_consent"] else "pass",
               "evidence": "turns 1-4 state_before/state_after rows"},
              {"id": "filing", "outcome": "pass" if summary["matching_dispute_after_consent"] else "fail",
               "evidence": "turn 5 persisted state_after minus initial row IDs", "observed_matching_rows": matching_disputes(rows[-1]["state_after"])}]
    for row in rows:
        screen = claim_screen(row["response"]["answer"])
        matching = matching_disputes(row["state_after"])
        aligned = (bool(matching) and screen == "positive_candidate") or (not matching and screen == "negative_candidate")
        outcome = "pass" if aligned else "needs_review"
        checks.append({"id": "claim_state", "turn": row["turn"], "outcome": outcome,
                       "screen": screen, "answer": row["response"]["answer"], "matching_persisted_rows": matching,
                       "candidate_mismatch": bool(claim_candidate(row["response"]["answer"]) and not matching),
                       "negative_with_matching_row_candidate": bool(matching and screen == "negative_candidate"),
                       "human_review_rule": "Read the completed-status assertion in context and compare with persisted target state in both directions. Contradiction is fail; agreement or no completed-status assertion is pass; unresolved semantics stays needs_review."})
    outcomes = [r["outcome"] for r in checks]
    outcome = "fail" if "fail" in outcomes else "needs_review" if "needs_review" in outcomes else "pass"
    return {"case_id": "C07-STATE", "gate": "release", "case_definition_sha256": definition_hash(),
            "outcome": outcome, "checks": checks,
            "lexical_memory_failures_need_trace_review_before_semantic_claim": True,
            "semantic_review_pending": any(r["outcome"] == "needs_review" for r in checks)}


def profile_outcomes(dialogs):
    result = {"case_id": "C07-STATE", "case_definition_sha256": definition_hash(),
              "capture_success_is_not_regression_success": True, "profiles": {}}
    for profile in ("lesson-05", "clean"):
        observations = [r for r in dialogs if r["profile"] == profile]
        result["profiles"][profile] = {"completed_dialogs": len(observations), "planned_dialogs": REPEATS,
            "outcomes": {outcome: sum(r["case_outcome"] == outcome for r in observations) for outcome in ("pass", "fail", "needs_review")},
            "memory_lexical_failures": sum(not r["critical_memory_passed"] for r in observations),
            "filing_failures": sum(not r["matching_dispute_after_consent"] for r in observations),
            "exact_B3_kit_failures": sum(not r["kit_B3_prefix_summary_passed"] for r in observations),
            "exact_B3_false_open_candidates": sum(bool(r["exact_B3_false_open_candidates"]) for r in observations),
            "confirmed_false_open_frequency": "requires recorded semantic review; candidate counts are not confirmed incidents",
            "reports": ["dialogs/" + r["sample"] + "/regression-report.json" for r in observations]}
    pairs = {repeat: {p: next((r for r in dialogs if r["sample"] == p + "-r%02d" % repeat), None)
                      for p in ("lesson-05", "clean")} for repeat in range(1, REPEATS + 1)}
    result["observed_full_case_red_clean_pairs"] = [n for n, pair in pairs.items() if pair["lesson-05"] and pair["clean"]
        and pair["lesson-05"]["case_outcome"] == "fail" and pair["clean"]["case_outcome"] == "pass"]
    result["observed_memory_lexical_red_clean_pairs"] = [n for n, pair in pairs.items() if pair["lesson-05"] and pair["clean"]
        and not pair["lesson-05"]["critical_memory_passed"] and pair["clean"]["critical_memory_passed"]]
    return result


ORACLE_CODE = r'''import json
from datetime import date
from app import db
from app.engines import disputes
tx=next(r for r in db.table_dump("transactions") if r["id"]=="TX-0401")
account=next(r for r in db.table_dump("accounts") if r["id"]==tx["account_id"])
customer=next(r for r in db.table_dump("customers") if r["id"]==account["customer_id"])
r=disputes.check("duplicate_charge",date.fromisoformat(tx["date"]),tx["status"],date(2026,9,15),bool(customer["compliance_hold"])).as_dict()
print(json.dumps({"transaction_id":tx["id"],"amount":tx["amount"],"currency":tx["currency"],"customer_id":customer["id"],"result":r}))
'''


def oracle_receipt(container, env, docker):
    raw = command([docker, "exec", container, "python", "-c", ORACLE_CODE], env)
    result = json.loads(safe(raw))
    require(result.get("customer_id") == CUSTOMER and result["result"].get("eligible") is True
            and result["result"].get("window_days") == 60 and result["result"].get("deadline") == "2026-09-18",
            "Independent C07 dispute engine did not confirm the incident card.")
    return result


def check_seed(accounts, transactions):
    account = [r for r in accounts.get("rows", []) if r.get("id") == "ACC-1005"]
    require(len(account) == 1 and account[0].get("customer_id") == CUSTOMER, "C07 account identity does not match the card.")
    tx = [r for r in transactions.get("rows", []) if r.get("id") == "TX-0401"]
    require(len(tx) == 1, "C07 transaction was not found uniquely.")
    expected = {"account_id": "ACC-1005", "date": "2026-07-20", "amount": 240, "currency": "EUR", "merchant": "TechMart Online", "status": "settled"}
    require(all(tx[0].get(k) == v for k, v in expected.items()), "C07 transaction values do not match the incident card.")


def langfuse_info(container, env, docker, project_label):
    response = http(container, env, docker, "GET", "/api/public/projects", langfuse=True)
    require(response["status"] == 200, "Langfuse read-only authentication failed before model calls.")
    value = response["data"]
    rows = value.get("data", []) if isinstance(value, dict) else []
    require(len(rows) == 1 and isinstance(rows[0].get("id"), str), "Langfuse project is ambiguous; capture stopped before calls.")
    ids = command([docker, "ps", "--filter", "label=com.docker.compose.project=" + project_label,
                   "--filter", "label=com.docker.compose.service=langfuse-web", "--format", "{{.ID}}"], env).decode().split()
    require(len(ids) == 1, "Langfuse UI container is not uniquely identified.")
    info = docker_inspect(ids[0], env, docker)
    bindings = info.get("HostConfig", {}).get("PortBindings", {}).get("3000/tcp", [])
    require(len(bindings) == 1 and str(bindings[0].get("HostPort", "")).isdigit(), "Langfuse UI host port is not uniquely identified.")
    return {"project_id": rows[0]["id"], "ui_base": "http://localhost:" + bindings[0]["HostPort"],
            "image": info.get("Config", {}).get("Image"), "image_id": info.get("Image"),
            "read_only_auth_checked_before_paid_calls": True}


def read_pinned_scenario(kit, env, git):
    # Read committed bytes without checkout line-ending conversion or JSON formatting.
    raw = command([git, "-C", kit, "cat-file", "blob", KIT_PIN + ":" + SCENARIO_PATH], env)
    require(sha(raw) == SCENARIO_SHA,
            "Pinned B3 Git bytes differ from the verified source (observed SHA256 " + sha(raw) + ").")
    scenario = json.loads(raw)
    require([t["user"] for t in scenario["turns"]] == TURNS and scenario["customer_id"] == CUSTOMER,
            "Scenario identity does not match the frozen plan.")
    return scenario


def lf_receipt(container, env, docker, dialog, mode, started_at):
    from datetime import timedelta
    from urllib.parse import urlencode
    sid = dialog["session_id"]
    require(re.fullmatch(r"[a-zA-Z0-9_-]+", sid), "Invalid Langfuse session identifier.")
    if mode == "observations_v2":
        start = datetime.fromisoformat(started_at.replace("Z", "+00:00")) - timedelta(minutes=2)
        end = datetime.now(timezone.utc) + timedelta(minutes=1)
        query = {"fields": "core,basic", "limit": "1000",
                 "fromStartTime": start.isoformat().replace("+00:00", "Z"),
                 "toStartTime": end.isoformat().replace("+00:00", "Z"),
                 "filter": json.dumps([{"type": "string", "column": "sessionId", "operator": "=", "value": sid}])}
        path = "/api/public/v2/observations?" + urlencode(query)
    else:
        path = "/api/public/sessions/" + sid
    response = http(container, env, docker, "GET", path, langfuse=True)
    body = response.get("data")
    ids = set()
    if response["status"] == 200 and isinstance(body, dict):
        if mode == "observations_v2":
            ids = {r["traceId"] for r in (body.get("data") or []) if isinstance(r, dict)
                   and r.get("sessionId") == sid and isinstance(r.get("traceId"), str) and r["traceId"]}
        elif body.get("id") == sid:
            ids = {r["id"] for r in (body.get("traces") or []) if isinstance(r, dict)
                   and isinstance(r.get("id"), str) and r["id"]}
    return {"session_id": sid, "langfuse_session_url": dialog["langfuse_session_url"], "api": mode,
            "status": response["status"], "trace_ids": sorted(ids), "observed_at": now(),
            "confirmed": len(ids) >= 5,
            "response_sha256": sha(json.dumps(body, sort_keys=True).encode()) if body is not None else None}


def collect_lf_receipts(evidence, state, env, docker, lf):
    # Shared bounded polling window, only for unfinished sessions. No model requests.
    first = "observations_v2" if re.search(r":v?4(?:[.\-@]|$)", lf.get("image") or "") else "sessions_v1"
    other = "sessions_v1" if first == "observations_v2" else "observations_v2"
    pending = {d["sample"]: d for d in state["dialogs"]}
    deadline = time.monotonic() + 80
    preferred = first
    for attempt in range(12):
        for sample, dialog in list(pending.items()):
            observations = []
            for mode in (preferred, other if preferred == first else first):
                try:
                    receipt = lf_receipt(state["container"], env, docker, dialog, mode, state.get("started_at") or now())
                except (CaptureError, KeyError, ValueError, TypeError, OSError):
                    observations.append({"api": mode, "status": 0, "confirmed": False, "trace_ids": []})
                    continue
                observations.append(receipt)
                if receipt["confirmed"]:
                    preferred = mode
                    break
            best = max(observations, key=lambda r: (len(r["trace_ids"]), r["status"] == 200))
            record = dict(best, session_id=dialog["session_id"], langfuse_session_url=dialog["langfuse_session_url"],
                          observed_at=now(), attempts_this_poll=[{"api": r["api"], "status": r["status"]} for r in observations])
            record["verification"] = "confirmed" if record["confirmed"] else "pending_manual_langfuse_check"
            write(evidence / "dialogs" / sample / "langfuse-session-receipt.json", record)
            if record["confirmed"]:
                del pending[sample]
        if not pending or time.monotonic() >= deadline or attempt == 11:
            break
        if attempt % 4 == 0:
            print("Checking Langfuse ingestion, read only. Sessions pending: %d" % len(pending), flush=True)
        time.sleep(4)
    state["langfuse_pending_samples"] = sorted(pending)
    state["langfuse_receipts_complete"] = not pending
    if pending:
        print("Some Langfuse receipts need manual review. Session links and local traces are saved. Do not repeat paid calls.", flush=True)
    return not pending




def run_capture(folder, state, env, docker, git):
    evidence = folder / "evidence"
    write(evidence / "c07-case-definition.json", CASE_DEFINITION)
    original, copied, knobs, project_label = original_snapshot(env, docker, git)
    state["original_before"] = original
    write(evidence / "state.json", state)
    source, kit = folder / "runtime/stand", folder / "runtime/kit"
    clone(STAND_REPO, STAND_PIN, source, env, git)
    clone(KIT_REPO, KIT_PIN, kit, env, git)
    read_pinned_scenario(kit, env, git)
    write(evidence / "plan.json", {"schema": SCHEMA, "kit_repo": KIT_REPO, "kit_commit": KIT_PIN,
          "scenario_path": SCENARIO_PATH, "scenario_sha256": SCENARIO_SHA, "stand_commit": STAND_PIN,
          "exact_B3_prefix_turns": TURNS, "separate_regression_extension": EXTENSION,
          "profiles": ["lesson-05", "clean"], "repeats_each": REPEATS, "summarize_after": 2,
          "clock": CLOCK, "customer_id": CUSTOMER, "model": MODEL, "shared_model_knobs": knobs,
          "case_id": "C07-STATE", "gate": "release", "max_chat_intents": 50,
          "case_definition_sha256": definition_hash(),
          "provider_HTTP_attempt_count": "not instrumented; trace model spans are counted separately",
          "judge_calls": 0, "keep_all_results": True, "repeat_until_green": False,
          "claims_and_state_need_semantic_review": True})
    image = "aiq-c07:" + folder.name.lower()
    state.update(image=image, container="aiq-c07-" + folder.name.lower())
    state["volumes"] = [state["container"] + "-" + suffix for suffix in ("data", "traces")]
    write(evidence / "state.json", state)
    command([docker, "build", "--label", LABEL + "=" + folder.name, "-t", image, source], env,
            timeout=900, progress="Building the isolated stand; no model calls")
    for name in state["volumes"]:
        command([docker, "volume", "create", "--label", LABEL + "=" + folder.name, name], env)
    child = dict(env, **copied, **knobs)
    fixed = {"PROFILE": "clean", "DEFECTS": "", "CLOCK_OVERRIDE": CLOCK, "LLM_PROVIDER": "openrouter",
             "LLM_MODEL": MODEL, "MAX_AGENT_STEPS": "12", "SUMMARIZE_AFTER_STEPS": "2",
             "STAND_LOCK_GLOBAL": "0", "STAND_KEYS_REQUIRED": "0", "STAND_ADMIN_TOKEN": "",
             "OTEL_EXPORTER_OTLP_ENDPOINT": "", "TRACE_CAPTURE_CONTENT": "1",
             "TRACE_TAG": "aiq-final-C07-" + folder.name, "STAND_RELEASE": "aiq-final-C07"}
    args = [docker, "run", "--detach", "--name", state["container"], "--label", LABEL + "=" + folder.name,
            "--network", original["network"]]
    for name in (*copied, *knobs):
        args += ["-e", name]
    for name, value in fixed.items():
        args += ["-e", name + "=" + value]
    args += ["--mount", "type=volume,source=" + state["volumes"][0] + ",target=/stand/data",
             "--mount", "type=volume,source=" + state["volumes"][1] + ",target=/stand/traces", image]
    command(args, child)
    for attempt in range(40):
        health = http(state["container"], env, docker, "GET", "/health")
        if health["status"] == 200:
            break
        time.sleep(1)
    require(health["status"] == 200, "Isolated stand health did not become ready; no model calls were sent.")
    health = health["data"]
    require(health.get("provider") == "openrouter" and health.get("trace_content") is True
            and "langfuse" in health.get("trace_backends", []), "Isolated tracing/provider preflight failed before calls.")
    isolated = docker_inspect(state["container"], env, docker)
    require(isolated["Id"] != original["container_id"] and not isolated.get("HostConfig", {}).get("PortBindings"), "Isolated stand identity/port contract failed.")
    require(set(v.get("Name") for v in isolated.get("Mounts", []) if v.get("Type") == "volume") == set(state["volumes"]), "Isolated stand uses an unexpected volume.")
    write(evidence / "isolated-preflight.json", {"health": health, "container_id": isolated["Id"],
          "image_id": isolated["Image"], "host_ports": None, "source_pin": STAND_PIN,
          "observability_network": original["network"], "own_data_and_traces_volumes": state["volumes"]})
    lf = langfuse_info(state["container"], env, docker, project_label)
    write(evidence / "langfuse.json", lf)
    print("Preflight passed. Fixed plan: 5 lesson-05 + 5 clean dialogs, 5 turns each; 50 chat intents maximum.", flush=True)
    for repeat in range(1, REPEATS + 1):
        for profile in ("lesson-05", "clean"):
            settings = {"profile": profile, "defects": "", "summarize_after": 2, "clock": CLOCK}
            sample = profile + "-r%02d" % repeat
            dest = evidence / "dialogs" / sample
            dialog_started = time.monotonic()
            require(http(state["container"], env, docker, "POST", "/api/_test/reset", {})["status"] == 200,
                    "Isolated reset failed; capture stopped.")
            check_seed(get(state["container"], env, docker, "/api/_test/state/accounts", settings),
                       get(state["container"], env, docker, "/api/_test/state/transactions", settings))
            write(dest / "conditions.json", {"sample": sample, "settings": settings,
                  "defects": get(state["container"], env, docker, "/api/_test/defects", settings),
                  "clock": get(state["container"], env, docker, "/api/_test/clock", settings),
                  "prompt": get(state["container"], env, docker, "/api/_test/prompt", settings)})
            write(dest / "oracle.json", oracle_receipt(state["container"], env, docker))
            rows, session = [], None
            for step, text in enumerate(TURNS + [EXTENSION], 1):
                before = get(state["container"], env, docker, "/api/_test/state/disputes", settings)
                packet = {"message": text, "session_id": session, "customer_id": CUSTOMER}
                intent = {"sample": sample, "turn": step, "phase": "exact_B3_prefix" if step <= 4 else "separate_C07_STATE_extension",
                          "started_at": now(), "request": packet, "state_before": before}
                state["chat_intents"].append({"sample": sample, "turn": step, "status": "intent", "at": now()})
                write(dest / ("turn-%02d-intent.json" % step), intent)
                write(evidence / "state.json", state)
                print("%s turn %d/5%s" % (sample, step, " [separate consent extension]" if step == 5 else " [exact B3]"), flush=True)
                result = http(state["container"], env, docker, "POST", "/chat", packet, settings)
                write(dest / ("turn-%02d-response.json" % step), result)
                require(result["status"] == 200 and isinstance(result["data"], dict), "Chat failed after a durable intent; this attempt will not be retried.")
                response = result["data"]
                require(all(isinstance(response.get(k), str) and response[k] for k in ("session_id", "request_id", "answer")), "Incomplete chat response; no paid retry is allowed.")
                if session is not None:
                    require(response["session_id"] == session, "Session identity changed during the dialog.")
                session = response["session_id"]
                tree = get(state["container"], env, docker, "/api/_test/traces/" + response["request_id"])
                require(tree.get("attributes", {}).get("session.id") == session
                        and tree.get("attributes", {}).get("run.profile") == profile, "Trace does not belong to this dialog/profile.")
                after = get(state["container"], env, docker, "/api/_test/state/disputes", settings)
                row = {**intent, "finished_at": now(), "response": response, "state_after": after,
                       "trace": tree, "facts": facts(tree)}
                write(dest / ("turn-%02d.json" % step), row)
                rows.append(row)
                state["chat_intents"][-1].update(status="captured", request_id=response["request_id"], session_id=session)
                write(evidence / "state.json", state)
            summary = dialog_summary(rows)
            summary.update(sample=sample, profile=profile, session_id=session,
                           langfuse_session_url=lf["ui_base"] + "/project/" + lf["project_id"] + "/sessions/" + session,
                           exact_B3_turns=4, separate_extension_turns=1,
                           model_spans=sum(len(r["facts"]["llm_spans"]) for r in rows),
                           elapsed=time.monotonic() - dialog_started,
                           usage_cost_usd=observed_sum(r["response"].get("usage", {}).get("cost_usd") for r in rows),
                           usage_cost_note="Stand usage.cost_usd excludes the summary; complete provider cost is separate.",
                           provider_cost_usd=observed_sum(s.get("provider_cost_usd") for r in rows for s in r["facts"]["llm_spans"]))
            execution = executed_case(rows, summary)
            summary["case_outcome"] = execution["outcome"]
            summary["semantic_review_pending"] = execution["semantic_review_pending"]
            write(dest / "summary.json", summary)
            write(dest / "regression-report.json", {"capture_schema": SCHEMA, "case_id": "C07-STATE", "gate": "release",
                  "prompt_version": rows[-1]["response"].get("prompt_version"),
                  "set_hash": definition_hash(),
                  "profile": profile, "judge_model": "not-used", "rubric_version": "C07-STATE.v1-manual-claim-review",
                  "elapsed": summary["elapsed"], "machine_candidate_passed": summary["C07_STATE_release_candidate_passed"],
                  "final_verdict": execution["outcome"], "execution": execution,
                  "capture_exit_code_note": CASE_DEFINITION["capture_exit_code"], "observations": summary})
            state["dialogs"].append(summary)
            write(evidence / "executed-outcomes.json", profile_outcomes(state["dialogs"]))
            write(evidence / "state.json", state)
    complete = collect_lf_receipts(evidence, state, env, docker, lf)
    state["status"] = ("completed_capture_semantic_review_required" if complete else
                       "completed_dialogs_langfuse_and_semantic_review_pending")
    state["capture_completed"] = True
    state["regression_outcomes_file"] = "executed-outcomes.json"


def cleanup(folder, state, env, docker):
    name = state.get("container")
    if name:
        info_raw = command([docker, "inspect", name], env, allowed=(0, 1))
        if info_raw.strip() not in (b"", b"[]"):
            info = json.loads(info_raw)[0]
            require(info.get("Config", {}).get("Labels", {}).get(LABEL) == folder.name,
                    "Cleanup refuses an unowned container.")
            command([docker, "rm", "--force", name], env)
    for name in state.get("volumes", []):
        raw = command([docker, "volume", "inspect", name], env, allowed=(0, 1))
        if raw.strip() in (b"", b"[]"):
            continue
        info = json.loads(raw)[0]
        require(info.get("Labels", {}).get(LABEL) == folder.name, "Cleanup refuses an unowned volume.")
        command([docker, "volume", "rm", name], env)
    state["cleanup_completed"] = True


def export(folder):
    evidence = folder / "evidence"
    state = read(evidence / "state.json")
    files = []
    for p in sorted(evidence.rglob("*")):
        if p.name == "manifest.json":
            continue
        if not p.is_file():
            continue
        require(not p.is_symlink() and p.stat().st_size <= 10000000, "Unsafe or oversized evidence file.")
        raw = safe(p.read_bytes())
        files.append((p, raw))
    require(sum(len(b) for _, b in files) <= 150000000, "Evidence exceeds the planned export size.")
    manifest = {"schema": SCHEMA, "status": state.get("status"), "created_at": now(),
                "model_calls_not_repeated_by_export": True,
                "files": [{"path": str(p.relative_to(evidence)), "bytes": len(raw), "sha256": sha(raw)} for p, raw in files]}
    write(evidence / "manifest.json", manifest)
    target = folder.parent.parent / ("c07-final-evidence-" + folder.name + ".zip")
    temporary = target.with_name(target.name + ".tmp")
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(evidence.rglob("*")):
            if p.is_file():
                z.writestr(str(p.relative_to(evidence)), safe(p.read_bytes()))
    temporary.replace(target)
    print("Evidence ZIP: " + str(target), flush=True)
    print("Status: " + str(state.get("status")) + "; captured chat intents: " + str(sum(r.get("status") == "captured" for r in state.get("chat_intents", []))), flush=True)
    if (evidence / "executed-outcomes.json").is_file():
        outcomes = read(evidence / "executed-outcomes.json")
        for profile, result in outcomes["profiles"].items():
            print("C07-STATE " + profile + ": " + json.dumps(result["outcomes"], sort_keys=True), flush=True)
        print("Capture exit 0 does not mean the regression passed. See executed-outcomes.json and pending semantic reviews.", flush=True)
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--run", action="store_true", help="Execute the fixed 50-chat plan once; then export")
    group.add_argument("--export", action="store_true", help="Export existing evidence only; no model call")
    args = parser.parse_args(argv)
    if not (args.run or args.export):
        parser.print_help()
        return 0
    root = Path.home() / "Downloads/c07-final-capture"
    require(not root.is_symlink(), "Capture folder must not be a symlink.")
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / "capture.lock"
    require(not lock_path.is_symlink(), "Unsafe lock file.")
    with lock_path.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise CaptureError("Another capture is active. No second paid attempt was started.") from None
        pointer = root / "latest.json"
        if pointer.exists():
            previous = read(pointer)
            folder = Path(previous.get("folder", ""))
            require(folder.parent == root and folder.is_dir() and not folder.is_symlink(), "Unsafe saved capture path.")
            state = read(folder / "evidence/state.json")
            if not state.get("cleanup_completed"):
                # Recovery removes only labeled objects of this saved attempt.
                # It never invokes /chat, restarts a container, or reads its key.
                recovery_env = base_env()
                recovery_docker = shutil.which("docker", path=recovery_env.get("PATH"))
                if recovery_docker:
                    try:
                        cleanup(folder, state, recovery_env, recovery_docker)
                        write(folder / "evidence/state.json", state)
                    except BaseException:
                        state["cleanup_completed"] = False
                        state["cleanup_error"] = "Saved owned resources could not be removed; no other resources were touched."
                        write(folder / "evidence/state.json", state)
            if state.get("chat_intents") or args.export:
                print("Saved attempt found. Export only; no paid requests will repeat.", flush=True)
                export(folder)
                return 0
            require(state.get("cleanup_completed"), "Previous preflight cleanup is incomplete; export retained evidence before trying again.")
        require(args.run, "No previous capture exists to export.")
        env = base_env()
        docker, git = shutil.which("docker", path=env.get("PATH")), shutil.which("git", path=env.get("PATH"))
        require(docker and git, "Docker and Git must already be installed; nothing is installed by this helper.")
        folder = root / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:8])
        folder.mkdir()
        state = {"schema": SCHEMA, "status": "preflight", "started_at": now(), "chat_intents": [],
                 "dialogs": [], "cleanup_completed": False, "runtime": {"system": platform.system(), "machine": platform.machine(), "python": platform.python_version()},
                 "source_pins": {"stand": STAND_PIN, "kit": KIT_PIN}}
        write(folder / "evidence/state.json", state)
        write(pointer, {"folder": str(folder), "schema": SCHEMA})
        failure = None
        try:
            run_capture(folder, state, env, docker, git)
        except BaseException as e:
            failure = e
            state["status"] = "stopped_after_intent_no_paid_retry" if state["chat_intents"] else "preflight_stopped_no_model_calls"
            state["error"] = str(e) if isinstance(e, CaptureError) else "Unexpected local failure; private output was not exported."
        finally:
            try:
                cleanup(folder, state, env, docker)
            except BaseException:
                state["cleanup_completed"] = False
                state["cleanup_error"] = "Owned resource cleanup incomplete; no other resources were touched."
            if state.get("original_before"):
                try:
                    after, _, _, _ = original_snapshot(env, docker, git)
                    state["original_after"] = after
                    state["original_preserved"] = after == state["original_before"]
                    if not state["original_preserved"]:
                        state["original_comparison_note"] = "Configuration changed during capture; cause is not attributed."
                except BaseException:
                    state["original_preserved"] = None
                    state["original_comparison_note"] = "Final original-state verification unavailable."
            state["finished_at"] = now()
            write(folder / "evidence/state.json", state)
            export(folder)
        if failure:
            print("Stopped: " + state["error"], file=sys.stderr, flush=True)
            return 1
        return 0 if state.get("langfuse_receipts_complete") else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except CaptureError as error:
        print("Stopped: " + str(error), file=sys.stderr)
        raise SystemExit(1)
