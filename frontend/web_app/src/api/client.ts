const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

export async function fetchDashboard() {
  const res = await fetch(`${API_BASE}/api/v1/poll/dashboard`);
  if (!res.ok) throw new Error('Failed to fetch dashboard');
  return res.json();
}

export async function fetchGuestMessages(caseId: string) {
  const res = await fetch(`${API_BASE}/api/v1/guest/poll?case_id=${encodeURIComponent(caseId)}`);
  if (!res.ok) throw new Error('Failed to fetch messages');
  return res.json();
}

export async function fetchFieldUpdates() {
  const res = await fetch(`${API_BASE}/api/v1/poll/field?status=active_decisions`);
  if (!res.ok) throw new Error('Failed to fetch field updates');
  return res.json();
}

export async function sendLandlordChat(caseId: string, text: string) {
  const res = await fetch(`${API_BASE}/api/v1/cases/${caseId}/messages`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, landlord_id: 'supervisor-1' }),
  });
  return res.json();
}

export async function sendReanalyze(caseId: string, additional_context: string) {
  const res = await fetch(`${API_BASE}/api/v1/cases/${caseId}/reanalyze`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ additional_context, landlord_id: 'supervisor-1' }),
  });
  return res.json();
}

export async function selectOption(caseId: string, solution_id: string, owner_consent_granted = true) {
  const res = await fetch(`${API_BASE}/api/v1/cases/${caseId}/select-option`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ solution_id, owner_consent_granted }),
  });
  return res.json();
}

export async function closeCase(caseId: string) {
  const res = await fetch(`${API_BASE}/api/v1/cases/${caseId}/close`, {
    method: 'POST',
  });
  return res.json();
}

export async function sendDispatchChat(dispatchId: string, text: string) {
  const res = await fetch(`${API_BASE}/api/v1/dispatches/${dispatchId}/messages`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sender_role: 'landlord', sender_name: 'Supervisor', text }),
  });
  return res.json();
}

export async function chaseDispatch(dispatchId: string, escalate = false) {
  const res = await fetch(`${API_BASE}/api/v1/dispatches/${dispatchId}/chase?escalate=${escalate ? 'true' : 'false'}`, {
    method: 'POST',
  });
  return res.json();
}

export function subscribeAgentProgress(caseId: string, onEvent: (ev: any) => void, onDone?: () => void) {
  const es = new EventSource(`${API_BASE}/api/v1/cases/${caseId}/progress/stream`);
  es.onmessage = (e) => onEvent(JSON.parse(e.data));
  es.addEventListener('done', () => {
    es.close();
    onDone?.();
  });
  es.onerror = () => es.close();
  return () => es.close();
}

export async function transcribeWithGradium(audioBlob: Blob, language = 'en'): Promise<string> {
  const form = new FormData();
  form.append('language', language);
  form.append('audio', audioBlob, 'voice.webm');
  const res = await fetch(`${API_BASE}/api/v1/voice/stt`, { method: 'POST', body: form });
  if (!res.ok) return '';
  const data = await res.json();
  return data.transcript || '';
}

export async function speakWithGradium(text: string, language = 'en') {
  const res = await fetch(`${API_BASE}/api/v1/voice/tts`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, language }),
  });
  if (!res.ok) return;
  const data = await res.json();
  if (data.audio_base64) {
    const audio = new Audio(`data:audio/wav;base64,${data.audio_base64}`);
    audio.play().catch(() => {});
  }
}

export function mediaUrl(path: string) {
  if (path.startsWith('gs://')) {
    return `${API_BASE}/api/v1/media?uri=${encodeURIComponent(path)}`;
  }
  return path.startsWith('http') ? path : `${API_BASE}${path}`;
}
