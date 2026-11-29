import React, { useEffect, useState } from 'react';
import { subscribeAgentProgress } from '../api/client';

export function AgentProgressStepper({ caseId, onComplete }: { caseId: string; onComplete: () => void }) {
  const [steps, setSteps] = useState<any[]>([]);

  useEffect(() => {
    setSteps([]);
    return subscribeAgentProgress(
      caseId,
      (ev) => setSteps((prev) => [...prev, ev]),
      () => onComplete(),
    );
  }, [caseId]);

  return (
    <div className="rounded-lg border border-indigo-200 bg-indigo-50 p-4 mb-4">
      <div className="flex items-center gap-2 font-semibold text-indigo-900 mb-2">
        <span className="inline-block h-2.5 w-2.5 rounded-full bg-indigo-600 animate-ping" />
        OrchestratorAgent working live...
      </div>
      <ul className="space-y-1.5 text-sm text-indigo-900">
        {steps.map((s) => (
          <li key={s.event_id} className="flex items-start gap-2">
            <span>{s.action === 'agent_step_completed' ? '✅' : '⏳'}</span>
            <span>
              <strong>{s.agent_name}:</strong> {s.summary}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
