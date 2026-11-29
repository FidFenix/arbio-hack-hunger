import React, { useState } from 'react';
import { sendReanalyze } from '../api/client';

export function LandlordReanalyzeBox({ caseId, onTriggered }: { caseId: string; onTriggered: () => void }) {
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (!note.trim()) return;
    setBusy(true);
    await sendReanalyze(caseId, note.trim());
    setNote('');
    setBusy(false);
    onTriggered();
  };

  return (
    <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 mt-4">
      <label className="block text-sm font-semibold text-amber-950 mb-1">
        Add Context or Constraints &amp; Re-Analyze
      </label>
      <textarea
        rows={2}
        value={note}
        onChange={(e) => setNote(e.target.value)}
        placeholder="e.g., Owner capped weekend repair at €150 — prioritize relocation or find another specialist..."
        className="w-full rounded-lg border p-2 text-sm bg-white mb-2"
      />
      <button
        disabled={busy}
        onClick={submit}
        className="px-4 py-2 rounded-lg bg-amber-600 text-white text-sm font-medium hover:bg-amber-700 disabled:opacity-50"
      >
        {busy ? 'Sending to Agents...' : 'Submit Context & Re-Analyze'}
      </button>
    </div>
  );
}
