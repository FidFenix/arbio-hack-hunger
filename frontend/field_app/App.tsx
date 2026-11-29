import React, { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  FlatList,
  KeyboardAvoidingView,
  Modal,
  Platform,
  SafeAreaView,
  ScrollView,
  StatusBar,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { AudioModule, RecordingPresets, setAudioModeAsync, useAudioRecorder } from 'expo-audio';

const API_BASE = (process.env.EXPO_PUBLIC_API_BASE_URL || 'https://arbio-backend-a6v3cccskq-ey.a.run.app').trim().replace(/\/$/, '');

interface WorkerProfile {
  person_id: string;
  name: string;
  role: string;
  city: string;
  languages: string[];
  shift_availability: string;
  active_job_count: number;
}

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
  const [workers, setWorkers] = useState<WorkerProfile[]>([]);
  const [selectedWorker, setSelectedWorker] = useState<WorkerProfile | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [loadError, setLoadError] = useState<string | null>(null);

  const [jobs, setJobs] = useState<any[]>([]);
  const [messages, setMessages] = useState<any[]>([]);
  const [chatByDispatch, setChatByDispatch] = useState<Record<string, string>>({});
  const [recordingFor, setRecordingFor] = useState<string | null>(null);
  const audioRecorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);

  const workerId = selectedWorker?.person_id || '';

  const loadWorkers = async () => {
    setLoadError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/field/workers`);
      if (!res.ok) {
        setLoadError(`HTTP ${res.status}`);
        return;
      }
      const data = await res.json();
      const list: WorkerProfile[] = data.workers || [];
      setWorkers(list);
      if (list.length > 0 && !selectedWorker) {
        // Auto-pick first worker with active jobs, else Sophie Wendt, else first
        const def = list.find((w) => w.active_job_count > 0) || list.find((w) => w.name.includes('Sophie')) || list[0];
        setSelectedWorker(def);
      }
    } catch (e: any) {
      setLoadError(e?.message || 'Failed to load workers');
    }
  };

  useEffect(() => {
    loadWorkers();
  }, []);

  const loadJobs = async (pid = workerId) => {
    if (!pid) return;
    try {
      const res = await fetch(`${API_BASE}/api/v1/field/jobs?person_id=${encodeURIComponent(pid)}`);
      if (res.ok) {
        const data = await res.json();
        setJobs(data.jobs || []);
        setMessages(data.messages || []);
      }
    } catch {
      // ignore transient poll errors
    }
  };

  useEffect(() => {
    if (!workerId) return;
    setJobs([]);
    setMessages([]);
    loadJobs(workerId);
    const id = setInterval(() => loadJobs(workerId), 4000);
    return () => clearInterval(id);
  }, [workerId]);

  const switchWorker = (w: WorkerProfile) => {
    setSelectedWorker(w);
    setPickerOpen(false);
    setSearch('');
  };

  const updateStatus = async (dispatchId: string, status: string) => {
    if (!workerId) return;
    await fetch(`${API_BASE}/api/v1/dispatches/${dispatchId}/status`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status, worker_id: workerId, resolution_notes: status === 'fixed' ? 'Completed on site' : '' }),
    });
    loadJobs(workerId);
    loadWorkers();
  };

  const toggleVoiceToLandlord = async (dispatchId: string) => {
    if (recordingFor === dispatchId) {
      try {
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
            body: JSON.stringify({
              sender_role: 'field_worker',
              sender_name: selectedWorker?.name || workerId,
              input_mode: 'voice',
              text: stt.transcript,
            }),
          });
          loadJobs(workerId);
        } else {
          Alert.alert('Gradium Voice', stt.warning || 'Could not transcribe audio.');
        }
      } catch (e: any) {
        setRecordingFor(null);
        Alert.alert('Gradium Voice Error', e?.message || 'Could not send voice note.');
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
    const text = (chatByDispatch[dispatchId] || '').trim();
    if (!text) return;
    try {
      const res = await fetch(`${API_BASE}/api/v1/dispatches/${dispatchId}/messages`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sender_role: 'field_worker',
          sender_name: selectedWorker?.name || workerId,
          text,
        }),
      });
      if (!res.ok) {
        Alert.alert('Send failed', `Server returned HTTP ${res.status}`);
        return;
      }
      setChatByDispatch((prev) => ({ ...prev, [dispatchId]: '' }));
      loadJobs(workerId);
    } catch (e: any) {
      Alert.alert('Send failed', e?.message || 'Network error sending message to landlord.');
    }
  };

  // Group jobs by building (property_id) so merged same-building requests render together in two boxes
  const buildingGroups = Object.values(
    jobs.reduce((acc: Record<string, { propertyId: string; buildingName: string; items: any[] }>, j) => {
      const key = j.property_id || j.unit_id || j.dispatch_id;
      if (!acc[key]) {
        acc[key] = {
          propertyId: key,
          buildingName: j.building_name || key,
          items: [],
        };
      }
      acc[key].items.push(j);
      return acc;
    }, {}),
  );

  const filteredWorkers = workers.filter((w) =>
    `${w.name} ${w.role} ${w.city} ${w.person_id}`.toLowerCase().includes(search.toLowerCase()),
  );

  const renderJobBox = (j: any, index?: number, isMerged?: boolean) => {
    const dispatchMsgs = messages.filter((m) => m.dispatch_id === j.dispatch_id);
    return (
      <View key={j.dispatch_id} style={[styles.card, isMerged && styles.mergedBox]}>
        <View style={styles.boxHeader}>
          <Text style={styles.title}>
            {isMerged && index !== undefined ? `Request #${index + 1} · ` : ''}
            {j.unit_name || j.unit_id} ({j.status.toUpperCase()})
          </Text>
        </View>
        {j.guest_name ? <Text style={styles.meta}>Guest: {j.guest_name} · {j.dispatch_id}</Text> : null}
        <Text style={styles.instructions}>{j.instructions}</Text>
        <Text style={styles.due}>Visit scheduled: {j.scheduled_at || j.due_at || 'ASAP'}</Text>
        <View style={styles.row}>
          <Button title="En Route" onPress={() => updateStatus(j.dispatch_id, 'en_route')} />
          <Button title="In Flat" onPress={() => updateStatus(j.dispatch_id, 'in_apartment')} />
          <Button title="Blocked" color="#dc2626" onPress={() => updateStatus(j.dispatch_id, 'blocked')} />
          <Button title="Finish & Close" color="#16a34a" onPress={() => updateStatus(j.dispatch_id, 'fixed')} />
        </View>

        {dispatchMsgs.length > 0 && (
          <View style={styles.threadBox}>
            {dispatchMsgs.map((m) => (
              <View
                key={m.message_id}
                style={[styles.msgBubble, m.sender_role === 'landlord' ? styles.landlordMsg : styles.workerMsg]}
              >
                <Text style={styles.msgSender}>
                  {m.sender_role === 'landlord' ? 'Landlord' : m.sender_name || 'You'}
                </Text>
                <Text style={styles.msgText}>{m.text}</Text>
              </View>
            ))}
          </View>
        )}

        <View style={styles.row}>
          <Button
            title={recordingFor === j.dispatch_id ? '⏹️' : '🎙️'}
            color={recordingFor === j.dispatch_id ? '#dc2626' : undefined}
            onPress={() => toggleVoiceToLandlord(j.dispatch_id)}
          />
          <TextInput
            style={styles.chatInput}
            value={chatByDispatch[j.dispatch_id] || ''}
            onChangeText={(val) => setChatByDispatch((prev) => ({ ...prev, [j.dispatch_id]: val }))}
            multiline
            numberOfLines={4}
            placeholder="Chat with Landlord (updates/blockers)..."
          />
          <Button title="Send" onPress={() => messageLandlord(j.dispatch_id)} />
        </View>
      </View>
    );
  };

  return (
    <SafeAreaView style={styles.root}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
        keyboardVerticalOffset={Platform.OS === 'ios' ? 12 : 0}
      >
        <Text style={styles.appTitle}>Field Worker</Text>

        {/* Active Field Worker Switcher Banner */}
        <TouchableOpacity
          style={styles.profileBar}
          onPress={() => {
            if (workers.length > 0) {
              loadWorkers();
              setPickerOpen(true);
            } else {
              loadWorkers();
            }
          }}
        >
          <View style={{ flex: 1 }}>
            <Text style={styles.profileName}>
              👷 {selectedWorker ? selectedWorker.name : loadError ? 'Tap to retry loading workers' : 'Loading workers...'}
            </Text>
            {selectedWorker ? (
              <Text style={styles.profileMeta}>
                {selectedWorker.role} · {selectedWorker.city || 'All cities'} · {jobs.length} task{jobs.length === 1 ? '' : 's'}
              </Text>
            ) : loadError ? (
              <Text style={[styles.profileMeta, { color: '#fca5a5' }]}>{loadError}</Text>
            ) : null}
          </View>
          <Text style={styles.switchBtn}>{selectedWorker ? 'Switch ▾' : 'Retry ↻'}</Text>
        </TouchableOpacity>

        <ScrollView
          style={styles.list}
          contentContainerStyle={styles.listContent}
          keyboardShouldPersistTaps="handled"
          keyboardDismissMode="interactive"
          automaticallyAdjustKeyboardInsets
          showsVerticalScrollIndicator
        >
          {jobs.length === 0 && selectedWorker && (
            <View style={styles.emptyCard}>
              <Text style={styles.emptyText}>No active tasks assigned to {selectedWorker.name} yet.</Text>
              <Text style={styles.emptySub}>Tap "Switch ▾" above to pick a worker with active dispatches.</Text>
            </View>
          )}
          {buildingGroups.map((group) =>
            group.items.length > 1 ? (
              <View key={group.propertyId} style={styles.mergedContainer}>
                <View style={styles.mergedBanner}>
                  <Text style={styles.mergedBannerTitle}>
                    🏢 MERGED VISIT · SAME BUILDING ({group.items.length} requests)
                  </Text>
                  <Text style={styles.mergedBannerSub}>{group.buildingName}</Text>
                </View>
                <View style={styles.mergedBoxesWrap}>
                  {group.items.map((j, idx) => renderJobBox(j, idx, true))}
                </View>
              </View>
            ) : (
              renderJobBox(group.items[0])
            ),
          )}
        </ScrollView>

        {/* Field Worker Switcher Modal */}
        <Modal visible={pickerOpen} animationType="slide" onRequestClose={() => setPickerOpen(false)}>
          <SafeAreaView style={styles.modalRoot}>
            <View style={styles.modalHeader}>
              <Text style={styles.modalTitle}>Switch Field Worker ({workers.length})</Text>
              <Button title="Close" onPress={() => setPickerOpen(false)} />
            </View>
            <TextInput
              style={styles.searchInput}
              value={search}
              onChangeText={setSearch}
              placeholder="Search by name, role, or city..."
            />
            <FlatList
              data={filteredWorkers}
              keyExtractor={(item) => item.person_id}
              renderItem={({ item }) => (
                <TouchableOpacity
                  style={[
                    styles.workerRow,
                    selectedWorker?.person_id === item.person_id && styles.workerRowActive,
                  ]}
                  onPress={() => switchWorker(item)}
                >
                  <View style={{ flex: 1 }}>
                    <Text style={styles.workerRowName}>{item.name}</Text>
                    <Text style={styles.workerRowMeta}>
                      {item.role} · {item.city || 'Remote'} · {item.shift_availability || 'Standard'}
                    </Text>
                  </View>
                  {item.active_job_count > 0 && (
                    <View style={styles.jobBadge}>
                      <Text style={styles.jobBadgeText}>
                        {item.active_job_count} task{item.active_job_count === 1 ? '' : 's'}
                      </Text>
                    </View>
                  )}
                </TouchableOpacity>
              )}
            />
          </SafeAreaView>
        </Modal>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    width: '100%',
    height: '100%',
    backgroundColor: '#f8fafc',
    paddingTop: Platform.OS === 'android' ? StatusBar.currentHeight || 0 : 0,
  },
  flex: { flex: 1, width: '100%', paddingHorizontal: 14, paddingTop: 10 },
  appTitle: { fontSize: 22, fontWeight: '800', color: '#0f172a', marginBottom: 8 },
  profileBar: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#0f172a',
    padding: 12,
    borderRadius: 12,
    marginBottom: 12,
  },
  profileName: { color: '#fff', fontSize: 16, fontWeight: '700' },
  profileMeta: { color: '#cbd5e1', fontSize: 12, marginTop: 2 },
  switchBtn: { color: '#a5b4fc', fontWeight: '700', fontSize: 13, marginLeft: 8 },
  list: { flex: 1, width: '100%' },
  listContent: { flexGrow: 1, paddingBottom: 120 },
  emptyCard: { backgroundColor: '#fff', padding: 18, borderRadius: 12, borderWidth: 1, borderColor: '#e2e8f0', alignItems: 'center' },
  emptyText: { fontWeight: '600', color: '#334155', fontSize: 14 },
  emptySub: { color: '#64748b', fontSize: 12, marginTop: 4 },
  card: { backgroundColor: '#fff', padding: 12, borderRadius: 10, marginBottom: 12, borderWidth: 1, borderColor: '#e2e8f0' },
  mergedContainer: {
    backgroundColor: '#eef2ff',
    borderWidth: 2,
    borderColor: '#4f46e5',
    borderRadius: 14,
    padding: 10,
    marginBottom: 14,
  },
  mergedBanner: { marginBottom: 8 },
  mergedBannerTitle: { color: '#312e81', fontWeight: '800', fontSize: 13 },
  mergedBannerSub: { color: '#4338ca', fontSize: 12, marginTop: 2 },
  mergedBoxesWrap: { gap: 8 },
  mergedBox: { marginBottom: 0, borderColor: '#a5b4fc', backgroundColor: '#ffffff' },
  boxHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  title: { fontWeight: '700', marginBottom: 4, color: '#0f172a' },
  meta: { fontSize: 12, color: '#475569', marginBottom: 4 },
  instructions: { fontSize: 13, color: '#1e293b' },
  due: { color: '#4f46e5', fontWeight: '600', marginVertical: 4 },
  threadBox: { marginTop: 8, paddingTop: 8, borderTopWidth: 1, borderTopColor: '#e2e8f0', gap: 6 },
  msgBubble: { padding: 8, borderRadius: 8 },
  landlordMsg: { backgroundColor: '#eef2ff' },
  workerMsg: { backgroundColor: '#f1f5f9' },
  msgSender: { fontSize: 11, fontWeight: '700', color: '#334155', marginBottom: 2 },
  msgText: { fontSize: 13, color: '#0f172a' },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginTop: 8, alignItems: 'center' },
  chatInput: { flex: 1, minHeight: 100, textAlignVertical: 'top', borderWidth: 1, borderColor: '#cbd5e1', borderRadius: 8, padding: 8 },
  modalRoot: { flex: 1, backgroundColor: '#fff', padding: 16 },
  modalHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 },
  modalTitle: { fontSize: 18, fontWeight: '700' },
  searchInput: { borderWidth: 1, borderColor: '#cbd5e1', borderRadius: 8, padding: 10, marginBottom: 12 },
  workerRow: { flexDirection: 'row', alignItems: 'center', padding: 12, borderBottomWidth: 1, borderBottomColor: '#e2e8f0' },
  workerRowActive: { backgroundColor: '#eef2ff' },
  workerRowName: { fontWeight: '700', fontSize: 15, color: '#0f172a' },
  workerRowMeta: { fontSize: 12, color: '#64748b', marginTop: 2 },
  jobBadge: { backgroundColor: '#dcfce7', paddingHorizontal: 8, paddingVertical: 4, borderRadius: 999 },
  jobBadgeText: { color: '#166534', fontWeight: '700', fontSize: 12 },
});
