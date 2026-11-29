import React, { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { chaseDispatch, closeCase, fetchDashboard, fetchFieldUpdates, selectOption, sendDispatchChat } from './api/client';
import { AgentProgressStepper } from './components/AgentProgressStepper';
import { GradiumMicButton } from './components/GradiumMicButton';
import { GuestChatPanel } from './components/GuestChatPanel';
import { LandlordReanalyzeBox } from './components/LandlordReanalyzeBox';
import { SolutionCards } from './components/SolutionCards';

type TabKey = 'live' | 'active' | 'auto' | 'history';

function parseUtcDate(raw?: string | null): Date | null {
  if (!raw) return null;
  const s = String(raw).trim();
  if (!s) return null;
  // ClickHouse DateTime64 UTC strings may omit 'Z'; treat naive ISO timestamps as UTC
  const normalized = /[zZ]|[+-]\d{2}:?\d{2}$/.test(s) ? s : `${s.replace(' ', 'T')}Z`;
  const d = new Date(normalized);
  return Number.isNaN(d.getTime()) ? null : d;
}

function formatCreatedDate(raw?: string | null): string {
  const d = parseUtcDate(raw);
  if (!d) return 'Unknown';
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatElapsedDuration(createdRaw?: string | null, endRaw?: string | null, nowMs?: number): string {
  const start = parseUtcDate(createdRaw);
  if (!start) return '';
  const end = endRaw ? parseUtcDate(endRaw) : null;
  const diffSec = Math.max(0, Math.floor(((end ? end.getTime() : nowMs ?? Date.now()) - start.getTime()) / 1000));
  const days = Math.floor(diffSec / 86400);
  const hours = Math.floor((diffSec % 86400) / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);
  const secs = diffSec % 60;
  if (days > 0) return `${days}d ${hours}h ${mins}m`;
  if (hours > 0) return `${hours}h ${mins}m ${secs}s`;
  if (mins > 0) return `${mins}m ${secs}s`;
  return `${secs}s`;
}

function isTicketSolved(c: any): boolean {
  return Boolean(c?.closed_at) || ['ai_self_service_attempt', 'self_resolved', 'awaiting_guest_confirmation', 'closed'].includes(c?.status);
}

function getStatusBadgeClass(status: string): string {
  if (status === 'awaiting_guest_input') return 'bg-amber-100 text-amber-800 font-semibold';
  if (status === 'awaiting_landlord_decision') return 'bg-indigo-100 text-indigo-800 font-semibold';
  if (['self_resolved', 'ai_self_service_attempt', 'closed'].includes(status)) return 'bg-emerald-100 text-emerald-800 font-semibold';
  return 'bg-slate-100 text-slate-700';
}

export default function App() {
  const [tab, setTab] = useState<TabKey>('live');
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [fieldReply, setFieldReply] = useState('');
  const [nowMs, setNowMs] = useState(() => Date.now());

  // Frontend-only 1-second ticker so request age updates live without extra backend calls
  useEffect(() => {
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  const { data: dash, refetch } = useQuery({
    queryKey: ['dashboard'],
    queryFn: fetchDashboard,
    refetchInterval: 3000,
  });

  const { data: fieldData, refetch: refetchField } = useQuery({
    queryKey: ['field-updates'],
    queryFn: fetchFieldUpdates,
    refetchInterval: 3000,
  });

  const allCases = Array.from(
    new Map((dash?.cases || []).map((c: any) => [c.case_id, c])).values(),
  ).sort(
    (a: any, b: any) =>
      (Number(b.urgency_score || 0) - Number(a.urgency_score || 0)) ||
      String(b.updated_at || '').localeCompare(String(a.updated_at || '')),
  );

  // Auto-open the Landlord chat whenever a new guest request arrives or updates
  const seenCaseTimestamps = useRef<Map<string, string>>(new Map());
  const initializedRef = useRef(false);

  useEffect(() => {
    if (!allCases.length) return;
    if (!initializedRef.current) {
      allCases.forEach((c: any) => seenCaseTimestamps.current.set(c.case_id, String(c.updated_at || '')));
      initializedRef.current = true;
      return;
    }
    const byNewest = [...allCases].sort((a: any, b: any) =>
      String(b.updated_at || '').localeCompare(String(a.updated_at || '')),
    );
    const newest = byNewest[0] as any;
    const prevTs = seenCaseTimestamps.current.get(newest.case_id);
    const isNewCase = prevTs === undefined;
    const isNewGuestUpdate =
      newest.source_channel === 'guest_app' &&
      prevTs !== String(newest.updated_at || '') &&
      ['intake', 'analyzing_agents'].includes(newest.status);

    allCases.forEach((c: any) => seenCaseTimestamps.current.set(c.case_id, String(c.updated_at || '')));

    if (isNewCase || isNewGuestUpdate) {
      if (['intake', 'analyzing_agents', 'awaiting_guest_input', 'awaiting_landlord_decision'].includes(newest.status)) {
        setTab('live');
      }
      setSelectedCaseId(newest.case_id);
    }
  }, [dash?.cases]);
  const filtered = allCases.filter((c: any) => {
    if (tab === 'live') return ['intake', 'analyzing_agents', 'awaiting_guest_input', 'awaiting_landlord_decision'].includes(c.status);
    if (tab === 'active') return ['dispatched', 'in_progress_field', 'awaiting_guest_confirmation'].includes(c.status);
    if (tab === 'auto') return ['ai_self_service_attempt', 'self_resolved'].includes(c.status);
    return c.status === 'closed';
  });

  const current = filtered.find((c: any) => c.case_id === selectedCaseId) || filtered[0] || null;
  const currentSols = (dash?.solutions || []).filter((s: any) => current && s.case_id === current.case_id);
  const currentTraces = (dash?.traces || []).filter((t: any) => current && t.case_id === current.case_id);
  const currentDispatches = (fieldData?.dispatches || []).filter((d: any) => current && d.case_id === current.case_id);

  return (
    <div className="min-h-screen flex flex-col">
      <header className="bg-slate-900 text-white px-6 py-4 flex items-center justify-between">
        <div className="font-bold text-lg">Arbio · Supervisor &amp; Landlord Operations</div>
        <nav className="flex gap-2">
          {([
            ['live', '1. Live Issues & Proposals'],
            ['active', '2. Active Decisions & Field Updates'],
            ['auto', '3. Auto-Resolved (>95%)'],
            ['history', '4. History & Audit'],
          ] as [TabKey, string][]).map(([k, label]) => (
            <button
              key={k}
              onClick={() => { setTab(k); setSelectedCaseId(null); }}
              className={`px-3 py-1.5 rounded-lg text-sm font-medium ${tab === k ? 'bg-indigo-600' : 'bg-slate-800 hover:bg-slate-700'}`}
            >
              {label}
            </button>
          ))}
        </nav>
      </header>

      {/* #1 Live Operations KPI Metrics Bar */}
      {dash?.metrics && (
        <div className="bg-slate-100 border-b px-6 py-3 grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="rounded-xl bg-white border px-4 py-2.5">
            <div className="text-[11px] font-semibold uppercase text-slate-500">🤖 AI Auto-Resolved (&gt;95%)</div>
            <div className="text-xl font-bold text-emerald-700 mt-0.5">
              {dash.metrics.auto_resolved_pct}%{' '}
              <span className="text-xs font-normal text-slate-500">({dash.metrics.auto_resolved_count}/{dash.metrics.total_cases})</span>
            </div>
          </div>
          <div className="rounded-xl bg-white border px-4 py-2.5">
            <div className="text-[11px] font-semibold uppercase text-slate-500">⚡ Avg Resolution Time</div>
            <div className="text-xl font-bold text-indigo-700 mt-0.5">
              {dash.metrics.avg_resolution_min > 0 ? `${dash.metrics.avg_resolution_min} min` : '—'}
            </div>
          </div>
          <div className="rounded-xl bg-white border px-4 py-2.5">
            <div className="text-[11px] font-semibold uppercase text-slate-500">🏢 Merged Visits Saved</div>
            <div className="text-xl font-bold text-slate-900 mt-0.5">{dash.metrics.merged_visits_saved}</div>
          </div>
          <div className="rounded-xl bg-white border px-4 py-2.5">
            <div className="text-[11px] font-semibold uppercase text-slate-500">🚨 Open High / Urgent</div>
            <div className={`text-xl font-bold mt-0.5 ${dash.metrics.open_urgent_count > 0 ? 'text-rose-600' : 'text-emerald-700'}`}>
              {dash.metrics.open_urgent_count}
            </div>
          </div>
        </div>
      )}

      <main className="flex-1 grid grid-cols-12 gap-6 p-6">
        <aside className="col-span-12 lg:col-span-4 space-y-2 max-h-[calc(100vh-7rem)] overflow-y-auto pr-1">
          <div className="flex items-center justify-between px-1 pb-1 text-xs font-semibold uppercase text-slate-500">
            <span>Tickets ({filtered.length})</span>
            <span>By priority</span>
          </div>
          {filtered.length === 0 && <div className="p-4 rounded-xl bg-white border text-sm text-slate-500">No cases in this tab.</div>}
          {filtered.map((c: any) => (
            <button
              key={c.case_id}
              onClick={() => setSelectedCaseId(c.case_id)}
              className={`w-full text-left p-4 rounded-xl border bg-white hover:border-indigo-400 ${
                current?.case_id === c.case_id ? 'ring-2 ring-indigo-600' : ''
              }`}
            >
              <div className="flex justify-between items-center text-xs mb-1">
                <span className="font-bold uppercase text-rose-700">{c.urgency}</span>
                <span className={`px-2 py-0.5 rounded ${getStatusBadgeClass(c.status)}`}>{c.status}</span>
              </div>
              <div className="font-semibold text-sm">{c.title}</div>
              <div className="text-xs text-slate-500 mt-1 flex flex-wrap items-center gap-1.5">
                <span>{c.guest_name} · {c.unit_id}</span>
                {c.is_recurring_unit && (
                  <span className="px-1.5 py-0.5 rounded bg-rose-100 text-rose-800 text-[10px] font-bold">
                    ⚠️ Recurring ({c.unit_issue_count}x)
                  </span>
                )}
              </div>
              <div className="flex justify-between items-center text-[11px] text-slate-500 mt-1.5 pt-1.5 border-t border-slate-100">
                <span>Created: {formatCreatedDate(c.created_at)}</span>
                <span className={`font-mono font-semibold ${isTicketSolved(c) ? 'text-emerald-700' : 'text-indigo-700'}`}>
                  {isTicketSolved(c)
                    ? `Solved in ${formatElapsedDuration(c.created_at, c.closed_at || c.updated_at, nowMs)}`
                    : `⏱ ${formatElapsedDuration(c.created_at, null, nowMs)}`}
                </span>
              </div>
            </button>
          ))}
        </aside>

        <section className="col-span-12 lg:col-span-8">
          {!current ? (
            <div className="p-8 rounded-xl bg-white border text-center text-slate-500">Select a case to inspect.</div>
          ) : (
            <div className="space-y-4">
              <div className="rounded-xl border bg-white px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
                <div className="flex flex-wrap items-center gap-2">
                  <span>
                    <span className="font-semibold text-slate-800">Request Created:</span>{' '}
                    {formatCreatedDate(current.created_at)}
                  </span>
                  {current.is_recurring_unit && (
                    <span className="px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 font-bold">
                      ⚠️ Recurring Unit Fault ({current.unit_issue_count}x history)
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-3">
                  <div className={`font-mono font-semibold ${isTicketSolved(current) ? 'text-emerald-700' : 'text-indigo-700'}`}>
                    {isTicketSolved(current)
                      ? `Solved in ${formatElapsedDuration(current.created_at, current.closed_at || current.updated_at, nowMs)}`
                      : `Elapsed: ${formatElapsedDuration(current.created_at, null, nowMs)}`}
                  </div>
                  {(tab === 'live' || tab === 'active') && current.status !== 'closed' && (
                    <button
                      type="button"
                      onClick={async () => {
                        await closeCase(current.case_id);
                        setSelectedCaseId(null);
                        refetch();
                      }}
                      className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold"
                    >
                      ✓ Close as Solved
                    </button>
                  )}
                </div>
              </div>

              {['intake', 'analyzing_agents'].includes(current.status) && (
                <AgentProgressStepper caseId={current.case_id} onComplete={() => refetch()} />
              )}

              <GuestChatPanel
                caseId={current.case_id}
                guestName={current.guest_name}
                unitId={current.unit_id}
                reservationId={current.reservation_id}
                language={current.preferred_language}
                readOnly={current.status === 'closed' || tab === 'history'}
              />

              {currentTraces[0] && (() => {
                let visualFindings = '';
                try {
                  const steps = JSON.parse(currentTraces[0].agent_steps_json || '[]');
                  const intakeStep = steps.find((s: any) => s.visual_findings);
                  if (intakeStep?.visual_findings) visualFindings = intakeStep.visual_findings;
                } catch {}
                return (
                  <div className="rounded-xl border bg-white p-4 space-y-2">
                    <div className="text-xs font-bold uppercase text-indigo-700">How the Agents Thought</div>
                    {visualFindings && (
                      <div className="rounded-lg bg-amber-50 border border-amber-200 px-3 py-2 text-sm text-amber-950">
                        <span className="font-semibold">📷 Image / Media Analysis:</span> {visualFindings}
                      </div>
                    )}
                    <p className="text-sm text-slate-800 whitespace-pre-line">{currentTraces[0].thinking_summary}</p>
                  </div>
                );
              })()}

              {tab === 'live' && currentSols.length > 0 && (
                <>
                  <SolutionCards
                    solutions={currentSols}
                    onApprove={async (sid) => {
                      await selectOption(current.case_id, sid, true);
                      refetch();
                      refetchField();
                    }}
                  />
                  <LandlordReanalyzeBox caseId={current.case_id} onTriggered={() => refetch()} />
                </>
              )}

              {tab === 'active' && currentDispatches.map((d: any) => {
                const assigned = JSON.parse(d.assigned_people_json || '[]');
                const workerName = assigned[0]?.name || d.department;
                const workerRole = assigned[0]?.role || d.department;
                const dMsgs = (fieldData?.dispatch_messages || []).filter((m: any) => m.dispatch_id === d.dispatch_id);
                const isMergedBuilding = String(d.instructions || '').includes('MERGED SAME BUILDING');
                const updatedDt = parseUtcDate(d.updated_at);
                const stuckMinutes = updatedDt ? Math.floor((nowMs - updatedDt.getTime()) / 60000) : 0;
                const needsChase = ['blocked', 'parts_ordered'].includes(d.status) || (d.status === 'assigned' && stuckMinutes >= 15);
                return (
                  <div key={d.dispatch_id} className="rounded-xl border bg-white p-4 space-y-2">
                    {isMergedBuilding && (
                      <div className="rounded-lg bg-indigo-50 border border-indigo-200 px-3 py-1.5 text-xs font-semibold text-indigo-800">
                        🏢 Merged Same-Building Visit · {d.building_name || d.property_id}
                      </div>
                    )}
                    {needsChase && (
                      <div className="rounded-lg bg-amber-50 border border-amber-300 px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-950">
                        <span className="font-semibold">
                          ⚡ SLA Chaser Alert: {d.status === 'assigned' ? `Assigned ${stuckMinutes}m ago without movement` : `Worker reported '${d.status}'`}
                        </span>
                      </div>
                    )}
                    <div className="flex flex-wrap justify-between items-center gap-2">
                      <div>
                        <div className="font-semibold text-sm text-slate-900">
                          Field Worker: <span className="text-emerald-700">{workerName}</span> ({workerRole})
                        </div>
                        <div className="text-xs text-slate-500">Dispatch {d.dispatch_id} · Due: {d.due_at || 'ASAP'}</div>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="px-2 py-0.5 rounded bg-indigo-100 text-indigo-800 text-xs font-bold">{d.status}</span>
                        <button
                          type="button"
                          onClick={async () => {
                            await chaseDispatch(d.dispatch_id, false);
                            refetchField();
                          }}
                          className="px-2.5 py-1 rounded-lg bg-amber-100 hover:bg-amber-200 text-amber-900 text-xs font-semibold"
                        >
                          🔔 Ping Worker
                        </button>
                        <button
                          type="button"
                          onClick={async () => {
                            await chaseDispatch(d.dispatch_id, true);
                            refetch();
                            refetchField();
                          }}
                          className="px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold"
                        >
                          🔄 Escalate &amp; Backup
                        </button>
                      </div>
                    </div>
                    <p className="text-xs text-slate-600">{d.instructions}</p>
                    {dMsgs.length > 0 && (
                      <div className="border-t pt-2 space-y-1.5 max-h-40 overflow-y-auto">
                        {dMsgs.map((m: any) => (
                          <div key={m.message_id} className={`p-2 rounded text-xs ${m.sender_role === 'field_worker' ? 'bg-amber-50' : 'bg-slate-100'}`}>
                            <span className="font-semibold">{m.sender_role === 'field_worker' ? workerName : 'You (Landlord)'}:</span> {m.text}
                          </div>
                        ))}
                      </div>
                    )}
                    <div className="flex gap-2 pt-2">
                      <GradiumMicButton onTranscript={(t) => setFieldReply((prev) => (prev ? `${prev} ${t}` : t))} />
                      <input
                        value={fieldReply}
                        onChange={(e) => setFieldReply(e.target.value)}
                        placeholder={`Private message to ${workerName} (Gradium voice/text)...`}
                        className="flex-1 rounded-lg border px-3 py-1.5 text-sm"
                      />
                      <button
                        onClick={async () => {
                          if (!fieldReply.trim()) return;
                          await sendDispatchChat(d.dispatch_id, fieldReply.trim());
                          setFieldReply('');
                          refetchField();
                        }}
                        className="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-medium"
                      >
                        Send to {workerName}
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
