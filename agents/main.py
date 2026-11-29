"""OrchestratorAgent entrypoint: 2s intake/re-eval loop + 15s BorderCaseWatcher loop."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from datetime import datetime, timezone

from agents.config import get_agent_settings
from agents.crew.autonomy_judge_agent import evaluate_autonomy_gate
from agents.crew.border_watcher import scan_border_cases
from agents.crew.context_policy_agent import run_context_and_policy
from agents.crew.intake_agent import run_intake_truth_check
from agents.crew.proposal_ranker_agent import generate_and_rank_proposals
from agents.crew.resource_agent import run_resource_assignment
from agents.tools.clickhouse_tools import emit_progress_event, fetch_unit_context, get_client, query_dicts
from agents.tools.memory_store import hydrate_memory, write_memory

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("arbio.orchestrator")

# Track exact (guest, latest_query) fingerprints already processed per case_id to prevent redundant agent runs
_processed_fingerprints: dict[str, str] = {}


async def process_case(case_row: dict) -> None:
    db = get_agent_settings().clickhouse_database
    case_id = case_row["case_id"]
    trace_id = f"trc-{uuid.uuid4().hex[:10]}"
    now = datetime.now(timezone.utc)

    interactions = query_dicts("SELECT * FROM guest_interactions WHERE case_id = %(cid)s ORDER BY created_at ASC", {"cid": case_id})
    latest_text = interactions[-1]["text_en"] if interactions else case_row.get("title", "")
    media_urls = [u for m in interactions for u in (m.get("media_urls") or [])]
    fingerprint = f"{case_row.get('guest_name', '')}|{case_row.get('status', '')}|{latest_text.strip().lower()}|media:{len(media_urls)}"
    if _processed_fingerprints.get(case_id) == fingerprint:
        log.info("Skipping duplicate agent run for %s (exact same query already analyzed)", case_id)
        return
    _processed_fingerprints[case_id] = fingerprint

    emit_progress_event(case_id, "OrchestratorAgent", "agent_step_started", "Hydrating case & landlord memory...", trace_id)
    memory = hydrate_memory(case_id=case_id, unit_id=case_row.get("unit_id", ""), guest_id=case_row.get("guest_name", ""))
    unit_ctx = fetch_unit_context(case_row.get("unit_id", ""))

    # Stage 1A: Intake & Truth-Check (Gemini 2.5 Flash over full conversation + KB)
    emit_progress_event(case_id, "IntakeTruthCheckAgent", "agent_step_started", "Reasoning over guest conversation & live ClickHouse truth...", trace_id)
    intake = run_intake_truth_check(
        latest_text,
        unit_ctx,
        media_urls=media_urls,
        interactions=interactions,
        language=case_row.get("preferred_language", "en"),
    )
    emit_progress_event(
        case_id,
        "IntakeTruthCheckAgent",
        "agent_step_completed",
        f"Summary: {intake.get('issue_summary', '')[:90]} (needs_more_info={intake.get('needs_more_info', False)})",
        trace_id,
    )

    # Stage 1B: Independent Autonomy Confidence Judge (>95% AND no field worker)
    judge = evaluate_autonomy_gate(intake)
    emit_progress_event(case_id, "AutonomyConfidenceJudgeAgent", "agent_step_completed", judge["reason"], trace_id)

    if judge["can_auto_resolve"] and case_row["status"] == "intake":
        get_client().insert(
            f"{db}.guest_interactions",
            [[
                f"int-{uuid.uuid4().hex[:10]}", case_id, case_row["reservation_id"], "ai_agent", "text",
                case_row["preferred_language"], intake["draft_self_service_reply"], intake["draft_self_service_reply"],
                "", "{}", [], 1, now
            ]],
        )
        get_client().insert(
            f"{db}.cases",
            [[
                case_id, case_row["unit_id"], case_row["reservation_id"], case_row["impacted_reservation_ids"],
                case_row["guest_name"], case_row["preferred_language"], case_row["source_channel"], case_row["title"],
                case_row["urgency"], case_row["urgency_score"], "ai_self_service_attempt", judge["accuracy_score"],
                case_row["root_cause_type"], 0, None, "", case_row["created_at"], now, None
            ]],
        )
        get_client().insert(
            f"{db}.agent_reasoning_traces",
            [[
                trace_id, case_id, "autonomous_self_service", judge["reason"],
                json.dumps([{"agent_name": "AutonomyConfidenceJudgeAgent", "finding": judge["reason"]}]),
                [f"unit:{case_row.get('unit_id', '')}"], "[]", now
            ]],
        )
        write_memory("case", case_id, "autonomous_attempt", judge["reason"])
        return

    # Stage 1C: Smart Clarification — if guest message is vague and non-emergency, auto-ask 1 diagnostic question
    last_sender = interactions[-1]["sender_role"] if interactions else "guest"
    if intake.get("needs_more_info") and intake.get("clarifying_question") and last_sender == "guest":
        q = intake["clarifying_question"]
        get_client().insert(
            f"{db}.guest_interactions",
            [[
                f"int-{uuid.uuid4().hex[:10]}", case_id, case_row["reservation_id"], "ai_agent", "text",
                case_row["preferred_language"], q, q, "", "{}", [], 0, now
            ]],
        )
        emit_progress_event(case_id, "IntakeTruthCheckAgent", "agent_step_completed", "Asked guest for missing diagnostic details in chat.", trace_id)

    # Stage 2: Parallel ContextPolicy + ResourceReasoningAssign (using Gemini trade keywords)
    emit_progress_event(case_id, "ContextPolicyAgent", "agent_step_started", "Checking cross-stay history, emails, building_part & relocation units...", trace_id)
    emit_progress_event(case_id, "ResourceReasoningAssignAgent", "agent_step_started", "Reasoning over ClickHouse people_snapshot (and Tavily fallback if needed)...", trace_id)
    ctx_policy, res_assign = await asyncio.gather(
        asyncio.to_thread(run_context_and_policy, case_row, unit_ctx, intake, memory),
        asyncio.to_thread(
            run_resource_assignment,
            (unit_ctx.get("unit") or {}).get("city", "Berlin"),
            intake.get("issue_summary") or latest_text,
            case_row.get("preferred_language", "en"),
            "",
            intake.get("recommended_trade_keywords") or None,
            case_row.get("unit_id", ""),
            case_id,
            case_row.get("created_at"),
        ),
    )
    emit_progress_event(case_id, "ContextPolicyAgent", "agent_step_completed", f"SLA={ctx_policy['sla_tier']}, building_part={ctx_policy['building_part']}, relocations={len(ctx_policy['relocation_units'])}", trace_id)
    emit_progress_event(case_id, "ResourceReasoningAssignAgent", "agent_step_completed", res_assign.get("agent_note") or f"Assigned {len(res_assign['assigned_people'])} candidate(s)", trace_id)

    # Same-building automatic dispatch merge: if an already-assigned field worker is going to the same building
    # AFTER this request's creation date with matching expertise, merge & auto-assign directly!
    merge_cand = res_assign.get("merge_candidate")
    if merge_cand:
        worker = merge_cand["worker"]
        merged_dispatch_id = f"dsp-{uuid.uuid4().hex[:10]}"
        merge_tag = f"[MERGED SAME BUILDING · {merge_cand['property_id']} · Paired with {merge_cand['existing_dispatch_id']}]"
        instructions = f"{merge_tag} {intake.get('issue_summary') or latest_text}"
        get_client().insert(
            f"{db}.field_dispatches",
            [[
                merged_dispatch_id,
                case_id,
                case_row["unit_id"],
                worker.get("role") or "Technician",
                worker.get("role") or "Technician",
                json.dumps([worker], ensure_ascii=False),
                instructions,
                merge_cand["due_at"],
                merge_cand["scheduled_at"],
                "assigned",
                "",
                "",
                "",
                "",
                0.0,
                0,
                [],
                now,
                None,
            ]],
        )
        visual_findings = (intake.get("visual_findings") or "").strip()
        get_client().insert(
            f"{db}.agent_reasoning_traces",
            [[
                trace_id, case_id, "same_building_auto_merge",
                merge_cand["reason"],
                json.dumps([
                    {
                        "agent_name": "IntakeTruthCheckAgent",
                        "finding": intake.get("issue_summary") or latest_text,
                        "visual_findings": visual_findings,
                    },
                    {
                        "agent_name": "ResourceReasoningAssignAgent",
                        "finding": merge_cand["reason"],
                    },
                ]),
                res_assign["evidence_refs"],
                "[]",
                now,
            ]],
        )
        get_client().insert(
            f"{db}.cases",
            [[
                case_id, case_row["unit_id"], case_row["reservation_id"], case_row["impacted_reservation_ids"],
                case_row["guest_name"], case_row["preferred_language"], case_row["source_channel"], case_row["title"],
                ctx_policy["sla_tier"], 90.0 if ctx_policy["sla_tier"] == "Urgent" else 75.0,
                "dispatched", judge["accuracy_score"], "building",
                0, case_row["owner_consent_at"], merged_dispatch_id, case_row["created_at"], now, None
            ]],
        )
        get_client().insert(
            f"{db}.guest_interactions",
            [[
                f"int-{uuid.uuid4().hex[:10]}", case_id, case_row["reservation_id"], "ai_agent", "text",
                case_row["preferred_language"],
                f"Good news! Our specialist {worker.get('name')} is already scheduled to visit your building on {merge_cand['scheduled_at']} and has been assigned to fix your issue during the same visit.",
                f"Good news! Our specialist {worker.get('name')} is already scheduled to visit your building on {merge_cand['scheduled_at']} and has been assigned to fix your issue during the same visit.",
                "", "{}", [], 0, now
            ]],
        )
        emit_progress_event(case_id, "ResourceReasoningAssignAgent", "agent_step_completed", f"Merged into same-building visit with {worker.get('name')} ({merged_dispatch_id})", trace_id)
        return

    # Stage 3: ProposalRankerAgent (Gemini tailored proposals + High-to-Low Top 3)
    emit_progress_event(case_id, "ProposalRankerAgent", "agent_step_started", "Generating & ranking tailored Top 3 proposals...", trace_id)
    top_3, ruled_out, thinking_summary = generate_and_rank_proposals(case_row, trace_id, ctx_policy, res_assign, intake)

    sol_rows = [
        [
            opt["solution_id"], case_id, trace_id, opt["rank"], opt["action_type"],
            opt["title"], opt["strategy"], opt["rationale"], "",
            json.dumps(opt["score_breakdown"]), opt["final_score"], float(opt["estimated_cost_eur"]),
            opt["eta"], [p["role"] for p in opt["assigned_people"]],
            json.dumps(opt["assigned_people"], ensure_ascii=False),
            1 if opt["requires_owner_consent"] else 0, opt["calendar_impact"],
            opt["draft_guest_msg"], "", 0, "", "", None, now,
        ]
        for opt in top_3
    ]
    get_client().insert(f"{db}.case_solutions", sol_rows)
    visual_findings = (intake.get("visual_findings") or "").strip()
    get_client().insert(
        f"{db}.agent_reasoning_traces",
        [[
            trace_id, case_id, "multi_agent_analysis",
            thinking_summary,
            json.dumps([
                {
                    "agent_name": "IntakeTruthCheckAgent",
                    "finding": f"{intake.get('issue_summary')} | missing={intake.get('missing_details')}",
                    "visual_findings": visual_findings,
                },
                {"agent_name": "AutonomyConfidenceJudgeAgent", "finding": judge["reason"]},
                {"agent_name": "ContextPolicyAgent", "finding": f"Matched emails={ctx_policy['matched_emails']}, ruled_out={ctx_policy['ruled_out_emails']}"},
                {"agent_name": "ResourceReasoningAssignAgent", "finding": res_assign.get("agent_note") or f"Selected {[p['name'] for p in res_assign['assigned_people']]}"},
            ]),
            ctx_policy["evidence_refs"] + res_assign["evidence_refs"],
            json.dumps(ruled_out),
            now,
        ]],
    )
    next_case_status = (
        "awaiting_guest_input"
        if (intake.get("needs_more_info") and not intake.get("safety_cues"))
        else "awaiting_landlord_decision"
    )
    get_client().insert(
        f"{db}.cases",
        [[
            case_id, case_row["unit_id"], case_row["reservation_id"], case_row["impacted_reservation_ids"],
            case_row["guest_name"], case_row["preferred_language"], case_row["source_channel"], case_row["title"],
            ctx_policy["sla_tier"], 90.0 if ctx_policy["sla_tier"] == "Urgent" else 70.0,
            next_case_status, judge["accuracy_score"], ctx_policy["root_cause_type"],
            1 if top_3[0]["requires_owner_consent"] else 0, case_row["owner_consent_at"],
            case_row["selected_option_id"], case_row["created_at"], now, None
        ]],
    )
    write_memory("case", case_id, "latest_analysis", f"Top-3 generated (trace={trace_id}); top1={top_3[0]['title']}")
    emit_progress_event(case_id, "ProposalRankerAgent", "agent_step_completed", f"Top 3 ready — Rank #1: {top_3[0]['title']} ({top_3[0]['final_score']})", trace_id)


_trigger_queue: asyncio.Queue[str] = asyncio.Queue()


async def handle_case_trigger(case_id: str) -> str:
    """Process a single case only if its latest state is intake or analyzing_agents."""
    rows = query_dicts(
        "SELECT * FROM cases WHERE case_id = %(cid)s ORDER BY updated_at DESC LIMIT 1",
        {"cid": case_id},
    )
    if rows and rows[0]["status"] in {"intake", "analyzing_agents"}:
        await process_case(rows[0])
        return "processed"
    status = rows[0]["status"] if rows else "missing"
    log.info("Ignoring trigger for %s (latest status=%s)", case_id, status)
    return f"ignored:{status}"


async def worker_loop() -> None:
    """Event-driven worker for startup-queued cases; sleeps completely idle otherwise."""
    log.info("OrchestratorAgent ready (event-driven mode — runs ONLY on conversation state changes)")
    while True:
        case_id = await _trigger_queue.get()
        try:
            await handle_case_trigger(case_id)
        except Exception as exc:
            log.warning("Orchestrator error for %s: %s", case_id, exc)
        finally:
            _trigger_queue.task_done()


async def startup_sync() -> None:
    """One-time startup check: handle any unprocessed border signals & pending intake cases once."""
    try:
        created = await asyncio.to_thread(scan_border_cases)
        if created:
            log.info("Startup BorderCaseWatcher created: %s", created)
        pending = query_dicts(
            "SELECT * FROM ("
            "  SELECT * FROM cases ORDER BY updated_at DESC LIMIT 1 BY case_id"
            ") WHERE status IN ('intake','analyzing_agents') ORDER BY updated_at ASC LIMIT 20"
        )
        for c in pending:
            await _trigger_queue.put(c["case_id"])
    except Exception as exc:
        log.warning("Startup sync error: %s", exc)


async def http_server() -> None:
    """HTTP server on $PORT: serves /health and event-driven POST /trigger."""
    port = int(os.getenv("PORT", "8080"))

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await reader.read(8192)
            text = raw.decode("utf-8", errors="ignore")
            first_line = text.splitlines()[0] if text else ""
            if first_line.startswith("POST /trigger"):
                body = text.split("\r\n\r\n", 1)[1] if "\r\n\r\n" in text else "{}"
                data = json.loads(body or "{}")
                cid = (data.get("case_id") or "").strip()
                outcome = await handle_case_trigger(cid) if cid else "missing_case_id"
                resp = json.dumps({"outcome": outcome, "case_id": cid}).encode("utf-8")
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                    + str(len(resp)).encode()
                    + b"\r\n\r\n"
                    + resp
                )
            else:
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\nok")
            await writer.drain()
        except Exception as exc:
            log.warning("HTTP handler error: %s", exc)
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "0.0.0.0", port)
    log.info("Event-driven HTTP server listening on 0.0.0.0:%s", port)
    async with server:
        await server.serve_forever()


async def main() -> None:
    await startup_sync()
    await asyncio.gather(http_server(), worker_loop())


if __name__ == "__main__":
    asyncio.run(main())
