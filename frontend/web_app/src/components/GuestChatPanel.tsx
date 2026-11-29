import React, { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { fetchGuestMessages, mediaUrl, sendLandlordChat, speakWithGradium } from '../api/client';
import { GradiumMicButton } from './GradiumMicButton';

interface GuestChatProps {
  caseId: string;
  guestName: string;
  unitId: string;
  reservationId: string;
  language: string;
  readOnly?: boolean;
}

export function GuestChatPanel({ caseId, guestName, unitId, reservationId, language, readOnly = false }: GuestChatProps) {
  const [reply, setReply] = useState('');
  const scrollRef = useRef<HTMLDivElement>(null);
  const { data, refetch } = useQuery({
    queryKey: ['guest-chat', caseId],
    queryFn: () => fetchGuestMessages(caseId),
    refetchInterval: 3000,
  });

  const messages = data?.messages || [];

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [caseId, messages.length]);

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reply.trim()) return;
    await sendLandlordChat(caseId, reply.trim());
    setReply('');
    refetch();
  };

  return (
    <div className="rounded-xl border bg-white overflow-hidden">
      {/* Guest Identity Banner */}
      <div className="bg-slate-50 border-b px-4 py-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="font-semibold text-sm text-slate-900">
            Talking to Guest: <span className="text-indigo-700">{guestName || 'Unknown Guest'}</span>
          </div>
          <div className="text-xs text-slate-500">
            Unit: <span className="font-mono">{unitId}</span> · Reservation: <span className="font-mono">{reservationId || 'N/A'}</span>
          </div>
        </div>
        <span className="px-2 py-0.5 rounded-full bg-indigo-100 text-indigo-800 text-xs font-bold uppercase">
          Lang: {language || 'en'}
        </span>
      </div>

      <div className="p-4">
        <div ref={scrollRef} className="space-y-2 max-h-64 overflow-y-auto mb-3 pr-1">
          {messages.map((m: any) => {
            const senderLabel =
              m.sender_role === 'guest'
                ? `${guestName || 'Guest'} (Guest)`
                : m.sender_role === 'ai_agent'
                  ? 'AI Agent'
                  : 'You (Landlord)';
            return (
              <div
                key={m.interaction_id}
                className={`p-2.5 rounded-lg text-sm ${
                  m.sender_role === 'guest' ? 'bg-slate-100' : m.sender_role === 'ai_agent' ? 'bg-indigo-50' : 'bg-emerald-50'
                }`}
              >
                <div className="flex items-center justify-between text-[11px] font-semibold text-slate-600 mb-0.5">
                  <span>{senderLabel} · {m.input_mode} ({m.language})</span>
                  <button
                    type="button"
                    title="Play via Gradium TTS"
                    onClick={() => speakWithGradium(m.text_en || m.raw_or_transcript_native || '', m.language || 'en')}
                    className="text-indigo-600 hover:text-indigo-800"
                  >
                    🔊
                  </button>
                </div>
                <div>{m.text_en || m.raw_or_transcript_native}</div>
                {(m.media_urls || []).map((u: string) => {
                  const lower = u.toLowerCase();
                  if (lower.endsWith('.mp4') || lower.endsWith('.mov')) {
                    return <video key={u} controls src={mediaUrl(u)} className="mt-2 rounded max-h-48" />;
                  }
                  if (lower.endsWith('.m4a') || lower.endsWith('.wav') || lower.endsWith('.mp3') || lower.endsWith('.webm') || lower.endsWith('.ogg')) {
                    return <audio key={u} controls src={mediaUrl(u)} className="mt-2 w-full" />;
                  }
                  return <img key={u} src={mediaUrl(u)} alt="guest attachment" className="mt-2 rounded max-h-48 object-contain" />;
                })}
              </div>
            );
          })}
        </div>
        {readOnly ? (
          <div className="text-xs text-slate-400 italic border-t pt-2 text-center">
            Archived conversation · Read-only audit log
          </div>
        ) : (
          <form onSubmit={handleSend} className="flex gap-2">
            <GradiumMicButton language={language} onTranscript={(t) => setReply((prev) => (prev ? `${prev} ${t}` : t))} />
            <input
              value={reply}
              onChange={(e) => setReply(e.target.value)}
              placeholder={`Reply directly to ${guestName || 'guest'} (text or Gradium voice)...`}
              className="flex-1 rounded-lg border px-3 py-2 text-sm"
            />
            <button className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-medium">Send</button>
          </form>
        )}
      </div>
    </div>
  );
}
