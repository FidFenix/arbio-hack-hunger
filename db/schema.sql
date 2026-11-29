-- Arbio POC · ClickHouse Schema (MergeTree + ReplacingMergeTree)
CREATE DATABASE IF NOT EXISTS arbio;

CREATE TABLE IF NOT EXISTS arbio.people_snapshot (
    person_id String,
    name String,
    person_type String,
    department String,
    description String,
    city String,
    languages Array(String),
    shift_availability String,
    experience_tags Array(String),
    contacts_json String,
    is_available UInt8 DEFAULT 1,
    updated_at DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (person_id);

CREATE TABLE IF NOT EXISTS arbio.units_snapshot (
    unit_id String,
    property_id String,
    name String,
    city String,
    building_part String,
    owner_name String,
    owner_budget_limit_eur Float64 DEFAULT 250.0,
    max_occupancy UInt8 DEFAULT 2,
    pets_allowed UInt8 DEFAULT 0,
    equipment_json String,
    smart_lock_json String,
    updated_at DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (unit_id);

CREATE TABLE IF NOT EXISTS arbio.reservations_snapshot (
    reservation_id String,
    unit_id String,
    listing_name String,
    guest_name String,
    guest_email String,
    preferred_language String DEFAULT 'en',
    channel_name String,
    arrival_date String,
    departure_date String,
    payment_state String,
    status String,
    total_price_eur Float64 DEFAULT 0.0,
    updated_at DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (unit_id, arrival_date, reservation_id);

CREATE TABLE IF NOT EXISTS arbio.knowledge_base (
    knowledge_id String,
    unit_id String,
    title String,
    tags Array(String),
    content_markdown String,
    ai_eligible UInt8 DEFAULT 1,
    is_stale UInt8 DEFAULT 0,
    updated_at DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (unit_id, knowledge_id);

CREATE TABLE IF NOT EXISTS arbio.external_signals (
    signal_id String,
    signal_type String, -- email | lock_battery | calendar_overlap | cleaning_repair
    received_at String,
    linked_unit_id String,
    subject_or_title String,
    payload_json String,
    is_read UInt8 DEFAULT 0,
    processed UInt8 DEFAULT 0,
    created_case_id String DEFAULT '',
    updated_at DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (signal_type, received_at, signal_id);

CREATE TABLE IF NOT EXISTS arbio.cases (
    case_id String,
    unit_id String,
    reservation_id String,
    impacted_reservation_ids Array(String),
    guest_name String,
    preferred_language String DEFAULT 'en',
    source_channel String DEFAULT 'guest_app',
    title String,
    urgency String DEFAULT 'Medium', -- Urgent | High | Medium | Low
    urgency_score Float64 DEFAULT 50.0,
    status String DEFAULT 'intake', -- intake | ai_self_service_attempt | self_resolved | analyzing_agents | awaiting_landlord_decision | dispatched | in_progress_field | awaiting_guest_confirmation | closed
    accuracy_score Float64 DEFAULT 0.0,
    root_cause_type String DEFAULT 'unit', -- unit | building | calendar
    owner_consent_required UInt8 DEFAULT 0,
    owner_consent_at Nullable(DateTime64(3, 'UTC')),
    selected_option_id String DEFAULT '',
    created_at DateTime64(3, 'UTC') DEFAULT now64(3),
    updated_at DateTime64(3, 'UTC') DEFAULT now64(3),
    closed_at Nullable(DateTime64(3, 'UTC'))
) ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (status, urgency_score, updated_at, case_id);

CREATE TABLE IF NOT EXISTS arbio.guest_interactions (
    interaction_id String,
    case_id String,
    reservation_id String,
    sender_role String, -- guest | ai_agent | landlord
    input_mode String,  -- voice | video | image | text | fallback_text
    language String DEFAULT 'en',
    raw_or_transcript_native String,
    text_en String,
    visual_findings String DEFAULT '',
    extracted_entities_json String DEFAULT '{}',
    media_urls Array(String),
    self_resolved UInt8 DEFAULT 0,
    created_at DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = MergeTree()
ORDER BY (case_id, created_at, interaction_id);

CREATE TABLE IF NOT EXISTS arbio.case_solutions (
    solution_id String,
    case_id String,
    trace_id String,
    rank UInt8,
    action_type String DEFAULT 'dispatch', -- dispatch | relocation | refund | request_info | escalation
    title String,
    strategy String,
    rationale String,
    ruled_out_notes String DEFAULT '',
    score_breakdown_json String DEFAULT '{}',
    final_score Float64 DEFAULT 0.0,
    estimated_cost_eur Float64 DEFAULT 0.0,
    eta String DEFAULT '',
    required_teams Array(String),
    assigned_people_json String DEFAULT '[]', -- [{person_id, name, role, source, expertise, due_at, contact_ref, assignment_reason}]
    requires_owner_consent UInt8 DEFAULT 0,
    calendar_impact String DEFAULT '',
    draft_guest_msg String DEFAULT '',
    draft_owner_msg String DEFAULT '',
    is_selected UInt8 DEFAULT 0,
    selected_by String DEFAULT '',
    decision_note String DEFAULT '',
    selected_at Nullable(DateTime64(3, 'UTC')),
    updated_at DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (case_id, rank, solution_id);

CREATE TABLE IF NOT EXISTS arbio.agent_reasoning_traces (
    trace_id String,
    case_id String,
    trigger_event String,
    thinking_summary String,
    agent_steps_json String DEFAULT '[]',
    evidence_refs Array(String),
    ruled_out_options_json String DEFAULT '[]',
    created_at DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = MergeTree()
ORDER BY (case_id, created_at, trace_id);

CREATE TABLE IF NOT EXISTS arbio.agent_memory (
    memory_scope String, -- case | landlord | unit | guest
    entity_id String,
    memory_key String,
    summary_text String,
    chosen_options_json String DEFAULT '[]',
    rejected_options_json String DEFAULT '[]',
    landlord_constraints Array(String),
    updated_at DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (memory_scope, entity_id, memory_key);

CREATE TABLE IF NOT EXISTS arbio.field_dispatches (
    dispatch_id String,
    case_id String,
    unit_id String,
    department String,
    assigned_team String,
    assigned_people_json String DEFAULT '[]',
    instructions String DEFAULT '',
    due_at String DEFAULT '',
    scheduled_at String DEFAULT '',
    status String DEFAULT 'assigned', -- assigned | en_route | in_apartment | fixed | blocked | parts_ordered
    resolution_notes String DEFAULT '',
    root_cause_found String DEFAULT '',
    work_performed String DEFAULT '',
    parts_info String DEFAULT '',
    actual_cost_eur Float64 DEFAULT 0.0,
    follow_up_needed UInt8 DEFAULT 0,
    resolved_by Array(String),
    updated_at DateTime64(3, 'UTC') DEFAULT now64(3),
    resolved_at Nullable(DateTime64(3, 'UTC'))
) ENGINE = ReplacingMergeTree(updated_at)
ORDER BY (assigned_team, status, updated_at, dispatch_id);

CREATE TABLE IF NOT EXISTS arbio.dispatch_messages (
    message_id String,
    dispatch_id String,
    case_id String,
    sender_role String, -- field_worker | landlord
    sender_name String DEFAULT '',
    input_mode String DEFAULT 'text', -- text | voice
    text String,
    media_urls Array(String),
    created_at DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = MergeTree()
ORDER BY (dispatch_id, created_at, message_id);

CREATE TABLE IF NOT EXISTS arbio.case_events_log (
    event_id String,
    case_id String,
    actor_type String, -- guest | agent | landlord | field_worker | system
    actor_id String,
    action String, -- agent_step_started | agent_step_completed | option_selected | landlord_reanalyze | dispatch_status | ...
    trace_id String DEFAULT '',
    summary String DEFAULT '',
    payload_json String DEFAULT '{}',
    event_ts DateTime64(3, 'UTC') DEFAULT now64(3)
) ENGINE = MergeTree()
ORDER BY (case_id, event_ts, event_id);
