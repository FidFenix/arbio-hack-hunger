import React from 'react';

export function SolutionCards({
  solutions,
  onApprove,
}: {
  solutions: any[];
  onApprove: (solutionId: string) => void;
}) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-4 my-4">
      {solutions.map((s) => {
        const people = JSON.parse(s.assigned_people_json || '[]');
        return (
          <div key={s.solution_id} className="rounded-xl border bg-white p-4 shadow-sm flex flex-col justify-between">
            <div>
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-bold uppercase px-2 py-0.5 rounded bg-emerald-100 text-emerald-800">
                  Rank #{s.rank} · Score {s.final_score}
                </span>
                <span className="text-xs text-slate-500">€{s.estimated_cost_eur} · {s.eta}</span>
              </div>
              <h4 className="font-semibold text-slate-900 mb-1">{s.title}</h4>
              <p className="text-xs text-slate-600 mb-3">{s.strategy}</p>
              {people.length > 0 && (
                <div className="border-t pt-2 space-y-1.5 mb-3">
                  <div className="text-xs font-semibold text-slate-700">Pre-Assigned People</div>
                  {people.map((p: any) => (
                    <div key={p.person_id} className="text-xs bg-slate-50 rounded p-2">
                      <div className="font-medium flex items-center justify-between">
                        <span>{p.name}</span>
                        {p.source === 'external_web_tavily' && (
                          <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px]">
                            External Web (Tavily)
                          </span>
                        )}
                      </div>
                      {p.expertise && <div className="text-slate-600">{p.expertise}</div>}
                      {p.due_at && <div className="text-indigo-700 font-medium">Due: {p.due_at}</div>}
                    </div>
                  ))}
                </div>
              )}
            </div>
            <button
              onClick={() => onApprove(s.solution_id)}
              className="w-full mt-2 py-2 px-3 rounded-lg bg-slate-900 text-white text-sm font-medium hover:bg-slate-800"
            >
              {s.action_type === 'request_info' ? 'Send Question to Guest' : `Approve & Dispatch Option ${s.rank}`}
            </button>
          </div>
        );
      })}
    </div>
  );
}
