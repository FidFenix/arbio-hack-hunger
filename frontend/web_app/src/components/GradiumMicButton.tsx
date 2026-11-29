import React, { useRef, useState } from 'react';
import { transcribeWithGradium } from '../api/client';

export function GradiumMicButton({
  language = 'en',
  onTranscript,
}: {
  language?: string;
  onTranscript: (text: string) => void;
}) {
  const [recording, setRecording] = useState(false);
  const [busy, setBusy] = useState(false);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<BlobPart[]>([]);

  const toggle = async () => {
    if (recording) {
      recorderRef.current?.stop();
      setRecording(false);
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      chunksRef.current = [];
      rec.ondataavailable = (e) => e.data.size > 0 && chunksRef.current.push(e.data);
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setBusy(true);
        const blob = new Blob(chunksRef.current, { type: 'audio/webm' });
        const transcript = await transcribeWithGradium(blob, language);
        setBusy(false);
        if (transcript) onTranscript(transcript);
      };
      recorderRef.current = rec;
      rec.start();
      setRecording(true);
    } catch {
      alert('Microphone access denied — you can type your message instead.');
    }
  };

  return (
    <button
      type="button"
      disabled={busy}
      onClick={toggle}
      title="Record voice via Gradium STT"
      className={`px-3 py-2 rounded-lg text-sm font-medium border ${
        recording
          ? 'bg-rose-600 text-white border-rose-700 animate-pulse'
          : 'bg-slate-100 text-slate-800 border-slate-300 hover:bg-slate-200'
      }`}
    >
      {busy ? '⏳' : recording ? '⏹️ Stop' : '🎙️'}
    </button>
  );
}
