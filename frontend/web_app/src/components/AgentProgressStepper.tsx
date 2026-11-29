import React, { useEffect, useState } from 'react';
import { subscribeAgentProgress } from '../api/client';

interface ProgressEvent {
  event_id: string;
  agent_name: string;
  action: string;
  summary: string;
  ts: string;
}

export function AgentProgressStepper({ caseId, onComplete }: { caseId: string; onComplete: () => void }) {
  const [steps, setSteps] = useState<ProgressEvent[]>([]);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    setSteps([]);
    return subscribeAgentProgress(
      caseId,
      (ev: ProgressEvent) => {
        setSteps((prev) => {
          // Start fresh when a new OrchestratorAgent run begins so old runs never flood the UI
          if (ev.agent_name === 'OrchestratorAgent' && ev.action === 'agent_step_started') {
            return [ev];
          }
          // Keep only the latest state per agent_name (no duplicate started + completed walls of text)
          const filtered = prev.filter((s) => s.agent_name !== ev.agent_name);
          return [...filtered, ev];
        });
      },
      () => onComplete(),
    );
  }, [caseId]);

  const latest = steps[steps.length - 1];

  return (
    <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 px-4 py-2.5 text-sm text-indigo-900">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <span className="inline-block h-2 w-2 shrink-0 rounded-full bg-indigo-600 animate-pulse" />
          <span className="font-medium truncate">
            {latest ? `Updating recommendations… (${latest.agent_name})` : 'Updating recommendations…'}
          </span>
        </div>
        {steps.length > 0 && (
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="text-xs font-medium text-indigo-700 hover:text-indigo-900 shrink-0"
          >
            {expanded ? 'Hide details ▴' : 'Details ▾'}
          </button>
        )}
      </div>

      {expanded && steps.length > 0 && (
        <ul className="mt-2.5 pt-2.5 border-t border-indigo-200/70 space-y-1 text-xs text-indigo-900">
          {steps.map((s) => (
            <li key={s.event_id} className="flex items-start gap-2">
              <span>{s.action === 'agent_step_completed' ? '✅' : '⏳'}</span>
              <span>
                <strong>{s.agent_name}:</strong> {s.summary}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
