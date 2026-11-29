import React, { useEffect, useState } from 'react';
import { Alert, Button, KeyboardAvoidingView, Platform, SafeAreaView, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { AudioModule, RecordingPresets, setAudioModeAsync, useAudioRecorder } from 'expo-audio';

const API_BASE = (process.env.EXPO_PUBLIC_API_BASE_URL || 'https://arbio-backend-a6v3cccskq-ey.a.run.app').trim().replace(/\/$/, '');
const DEFAULT_WORKER_ID = 'ee1603d1d91df0af67ac0065'; // Sophie Wendt

function postFormData(url: string, form: FormData): Promise<any> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url);
    xhr.onload = () => {
      try {
        const parsed = JSON.parse(xhr.responseText || '{}');
        if (xhr.status >= 200 && xhr.status < 300) resolve(parsed);
        else reject(new Error(parsed.detail || `HTTP ${xhr.status}`));
      } catch {
        reject(new Error(`HTTP ${xhr.status}`));
      }
    };
    xhr.onerror = () => reject(new Error('Network error while uploading audio'));
    xhr.send(form);
  });
}

export default function App() {
  const [workerId, setWorkerId] = useState(DEFAULT_WORKER_ID);
  const [jobs, setJobs] = useState<any[]>([]);
  const [chatText, setChatText] = useState('');
  const [recordingFor, setRecordingFor] = useState<string | null>(null);
  const audioRecorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);

  const loadJobs = async () => {
    const res = await fetch(`${API_BASE}/api/v1/field/jobs?person_id=${encodeURIComponent(workerId)}`);
    if (res.ok) {
      const data = await res.json();
      setJobs(data.jobs || []);
    }
  };

  useEffect(() => {
    loadJobs();
    const id = setInterval(loadJobs, 5000);
    return () => clearInterval(id);
  }, [workerId]);

  const updateStatus = async (dispatchId: string, status: string) => {
    await fetch(`${API_BASE}/api/v1/dispatches/${dispatchId}/status`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status, worker_id: workerId, resolution_notes: status === 'fixed' ? 'Completed on site' : '' }),
    });
    loadJobs();
  };

  const toggleVoiceToLandlord = async (dispatchId: string) => {
    if (recordingFor === dispatchId) {
      await audioRecorder.stop();
      setRecordingFor(null);
      const uri = audioRecorder.uri;
      if (!uri) return;
      const form = new FormData();
      form.append('language', 'en');
      form.append('audio', { uri, name: 'field_voice.m4a', type: 'audio/m4a' } as any);
      const stt = await postFormData(`${API_BASE}/api/v1/voice/stt`, form);
      if (stt.transcript) {
        await fetch(`${API_BASE}/api/v1/dispatches/${dispatchId}/messages`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ sender_role: 'field_worker', sender_name: workerId, input_mode: 'voice', text: stt.transcript }),
        });
        loadJobs();
      } else {
        Alert.alert('Gradium Voice', stt.warning || 'Could not transcribe audio.');
      }
      return;
    }
    const perm = await AudioModule.requestRecordingPermissionsAsync();
    if (!perm.granted) {
      Alert.alert('Microphone permission required', 'Allow mic access to use Gradium voice.');
      return;
    }
    try {
      await setAudioModeAsync({
        allowsRecording: true,
        playsInSilentMode: true,
      });
      await audioRecorder.prepareToRecordAsync();
      audioRecorder.record();
      setRecordingFor(dispatchId);
    } catch (e: any) {
      Alert.alert('Voice recording error', e?.message || 'Could not start recording.');
    }
  };

  const messageLandlord = async (dispatchId: string) => {
    if (!chatText.trim()) return;
    await fetch(`${API_BASE}/api/v1/dispatches/${dispatchId}/messages`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sender_role: 'field_worker', sender_name: workerId, text: chatText.trim() }),
    });
    setChatText('');
    loadJobs();
  };

  return (
    <SafeAreaView style={styles.root}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
        keyboardVerticalOffset={Platform.OS === 'ios' ? 12 : 0}
      >
        <Text style={styles.header}>Arbio Field Worker · Jobs & Landlord Chat</Text>
        <TextInput style={styles.input} value={workerId} onChangeText={setWorkerId} placeholder="Enter person_id..." />
        <ScrollView style={styles.list} keyboardShouldPersistTaps="handled">
          {jobs.map((j) => (
            <View key={j.dispatch_id} style={styles.card}>
              <Text style={styles.title}>{j.dispatch_id} · {j.status.toUpperCase()}</Text>
              <Text>{j.instructions}</Text>
              <Text style={styles.due}>Due: {j.due_at || 'ASAP'}</Text>
              <View style={styles.row}>
                <Button title="En Route" onPress={() => updateStatus(j.dispatch_id, 'en_route')} />
                <Button title="In Flat" onPress={() => updateStatus(j.dispatch_id, 'in_apartment')} />
                <Button title="Blocked" color="#dc2626" onPress={() => updateStatus(j.dispatch_id, 'blocked')} />
                <Button title="Finish & Close" color="#16a34a" onPress={() => updateStatus(j.dispatch_id, 'fixed')} />
              </View>
              <View style={styles.row}>
                <Button
                  title={recordingFor === j.dispatch_id ? '⏹️' : '🎙️'}
                  color={recordingFor === j.dispatch_id ? '#dc2626' : undefined}
                  onPress={() => toggleVoiceToLandlord(j.dispatch_id)}
                />
                <TextInput
                  style={styles.chatInput}
                  value={chatText}
                  onChangeText={setChatText}
                  multiline
                  numberOfLines={4}
                  placeholder="Chat with Landlord (updates/blockers)..."
                />
                <Button title="Send" onPress={() => messageLandlord(j.dispatch_id)} />
              </View>
            </View>
          ))}
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#f8fafc' },
  flex: { flex: 1, padding: 16 },
  header: { fontSize: 18, fontWeight: '700', marginBottom: 10 },
  input: { backgroundColor: '#fff', borderWidth: 1, borderColor: '#cbd5e1', borderRadius: 8, padding: 8, marginBottom: 12 },
  list: { flex: 1 },
  card: { backgroundColor: '#fff', padding: 12, borderRadius: 10, marginBottom: 12, borderWidth: 1, borderColor: '#e2e8f0' },
  title: { fontWeight: '700', marginBottom: 4 },
  due: { color: '#4f46e5', fontWeight: '600', marginVertical: 4 },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 8, alignItems: 'center' },
  chatInput: { flex: 1, minHeight: 100, textAlignVertical: 'top', borderWidth: 1, borderColor: '#cbd5e1', borderRadius: 8, padding: 8 },
});
