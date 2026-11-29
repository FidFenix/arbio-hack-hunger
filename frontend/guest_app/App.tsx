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
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import * as ImagePicker from 'expo-image-picker';
import { AudioModule, RecordingPresets, setAudioModeAsync, useAudioRecorder } from 'expo-audio';

const API_BASE = (process.env.EXPO_PUBLIC_API_BASE_URL || 'https://arbio-backend-a6v3cccskq-ey.a.run.app').trim().replace(/\/$/, '');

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
    xhr.onerror = () => reject(new Error('Network error while uploading media'));
    xhr.send(form);
  });
}

interface GuestProfile {
  reservation_id: string;
  guest_name: string;
  guest_email: string;
  preferred_language: string;
  unit_id: string;
  unit_name: string;
  city: string;
  building_part: string;
  arrival_date: string;
  departure_date: string;
  active_case_id: string | null;
}

export default function App() {
  const [guests, setGuests] = useState<GuestProfile[]>([]);
  const [selectedGuest, setSelectedGuest] = useState<GuestProfile | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [search, setSearch] = useState('');

  const [caseId, setCaseId] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [messages, setMessages] = useState<any[]>([]);
  const [isRecording, setIsRecording] = useState(false);
  const audioRecorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);

  // Load all guests + room/city info from ClickHouse via FastAPI
  const loadGuests = async () => {
    setLoadError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/guests`);
      if (!res.ok) {
        setLoadError(`HTTP ${res.status} from ${API_BASE}`);
        return;
      }
      const data = await res.json();
      const list: GuestProfile[] = data.guests || [];
      setGuests(list);
      if (list.length > 0) {
        const defaultGuest = list.find((g) => g.guest_name.includes('Anna')) || list[0];
        setSelectedGuest(defaultGuest);
        setCaseId(defaultGuest.active_case_id);
      } else {
        setLoadError('No guests found in database');
      }
    } catch (e: any) {
      console.warn('Failed to load guests:', e);
      setLoadError(`${e?.message || 'Network error'} (${API_BASE})`);
    }
  };

  useEffect(() => {
    loadGuests();
  }, []);

  // Poll messages for the active guest's case
  useEffect(() => {
    if (!caseId) {
      setMessages([]);
      return;
    }
    const poll = async () => {
      const res = await fetch(`${API_BASE}/api/v1/guest/poll?case_id=${caseId}`);
      if (res.ok) {
        const data = await res.json();
        setMessages(data.messages || []);
      }
    };
    poll();
    const id = setInterval(poll, 2000);
    return () => clearInterval(id);
  }, [caseId]);

  const switchGuest = (g: GuestProfile) => {
    setSelectedGuest(g);
    setCaseId(g.active_case_id);
    setMessages([]);
    setPickerOpen(false);
  };

  const sendText = async () => {
    if (!text.trim() || !selectedGuest) return;
    const res = await fetch(`${API_BASE}/api/v1/intake/text`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        reservation_id: selectedGuest.reservation_id,
        unit_id: selectedGuest.unit_id,
        guest_name: selectedGuest.guest_name,
        language: selectedGuest.preferred_language || 'en',
        text: text.trim(),
        case_id: caseId,
      }),
    });
    const data = await res.json();
    if (data.case_id) setCaseId(data.case_id);
    setText('');
  };

  const uploadAsset = async (asset: ImagePicker.ImagePickerAsset, mode: 'image' | 'video') => {
    if (!selectedGuest) return;
    try {
      const form = new FormData();
      form.append('reservation_id', selectedGuest.reservation_id);
      form.append('unit_id', selectedGuest.unit_id);
      form.append('guest_name', selectedGuest.guest_name);
      form.append('language', selectedGuest.preferred_language || 'en');
      form.append('input_mode', mode);
      if (caseId) form.append('case_id', caseId);
      form.append('files', {
        uri: asset.uri,
        name: asset.fileName || `capture.${mode === 'video' ? 'mp4' : 'jpg'}`,
        type: asset.mimeType || (mode === 'video' ? 'video/mp4' : 'image/jpeg'),
      } as any);
      const data = await postFormData(`${API_BASE}/api/v1/intake/media`, form);
      if (data.case_id) setCaseId(data.case_id);
    } catch (e: any) {
      Alert.alert('Upload failed', e?.message || 'Could not upload photo/video.');
    }
  };

  const captureFromCamera = async (mode: 'image' | 'video') => {
    const perm = await ImagePicker.requestCameraPermissionsAsync();
    if (!perm.granted) {
      Alert.alert('Camera permission required', 'Please allow camera access to take a photo or video.');
      return;
    }
    const result = await ImagePicker.launchCameraAsync({
      mediaTypes: mode === 'video' ? ['videos'] : ['images'],
      quality: 0.8,
      videoMaxDuration: 30,
    });
    if (!result.canceled && result.assets?.[0]) {
      await uploadAsset(result.assets[0], mode);
    }
  };

  const toggleGradiumVoice = async () => {
    if (!selectedGuest) return;
    if (isRecording) {
      try {
        await audioRecorder.stop();
        setIsRecording(false);
        const uri = audioRecorder.uri;
        if (!uri) return;
        const form = new FormData();
        form.append('language', selectedGuest.preferred_language || 'en');
        form.append('audio', { uri, name: 'voice.m4a', type: 'audio/m4a' } as any);
        const stt = await postFormData(`${API_BASE}/api/v1/voice/stt`, form);
        if (stt.transcript) {
          const res = await fetch(`${API_BASE}/api/v1/intake/text`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              reservation_id: selectedGuest.reservation_id,
              unit_id: selectedGuest.unit_id,
              guest_name: selectedGuest.guest_name,
              language: selectedGuest.preferred_language || 'en',
              text: stt.transcript,
              input_mode: 'voice',
              case_id: caseId,
            }),
          });
          const data = await res.json();
          if (data.case_id) setCaseId(data.case_id);
        } else {
          Alert.alert('Gradium Voice', stt.warning || 'Could not transcribe audio — please type below.');
        }
      } catch (e: any) {
        setIsRecording(false);
        Alert.alert('Gradium Voice Error', e?.message || 'Could not process voice note.');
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
      setIsRecording(true);
    } catch (e: any) {
      Alert.alert('Voice recording error', e?.message || 'Could not start recording.');
    }
  };

  const pickFromGallery = async () => {
    const result = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ['images', 'videos'],
      quality: 0.8,
    });
    if (!result.canceled && result.assets?.[0]) {
      const asset = result.assets[0];
      const mode = asset.type === 'video' ? 'video' : 'image';
      await uploadAsset(asset, mode);
    }
  };

  const filteredGuests = guests.filter((g) =>
    `${g.guest_name} ${g.unit_name} ${g.city}`.toLowerCase().includes(search.toLowerCase()),
  );

  return (
    <SafeAreaView style={styles.root}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
        keyboardVerticalOffset={Platform.OS === 'ios' ? 12 : 0}
      >
        {/* Active Simulated Guest Identity Card */}
        <TouchableOpacity
          style={styles.profileBar}
          onPress={() => (selectedGuest ? setPickerOpen(true) : loadGuests())}
        >
          <View style={{ flex: 1 }}>
            <Text style={styles.profileName}>
              👤 {selectedGuest ? selectedGuest.guest_name : loadError ? 'Tap to retry loading guests' : 'Loading guests...'}
            </Text>
            {selectedGuest ? (
              <Text style={styles.profileMeta}>
                {selectedGuest.unit_name} · {selectedGuest.city || selectedGuest.unit_id} ({selectedGuest.preferred_language.toUpperCase()})
              </Text>
            ) : loadError ? (
              <Text style={[styles.profileMeta, { color: '#fca5a5' }]}>{loadError}</Text>
            ) : null}
          </View>
          <Text style={styles.switchBtn}>{selectedGuest ? 'Switch ▾' : 'Retry ↻'}</Text>
        </TouchableOpacity>

        <ScrollView style={styles.chat} keyboardShouldPersistTaps="handled">
          {messages.map((m) => (
            <View key={m.interaction_id} style={styles.bubble}>
              <Text style={styles.role}>
                {m.sender_role === 'guest' ? selectedGuest?.guest_name || 'Guest' : m.sender_role} ({m.input_mode})
              </Text>
              <Text>{m.text_en || m.raw_or_transcript_native}</Text>
            </View>
          ))}
        </ScrollView>

        <View style={styles.row}>
          <Button title={isRecording ? '⏹️ Stop Voice' : '🎙️ Voice'} color={isRecording ? '#dc2626' : undefined} onPress={toggleGradiumVoice} />
          <Button title="📷 Photo" onPress={() => captureFromCamera('image')} />
          <Button title="🎥 Video" onPress={() => captureFromCamera('video')} />
          <Button title="🖼️ Gallery" onPress={pickFromGallery} />
        </View>
        <View style={styles.row}>
          <TextInput
            style={styles.input}
            value={text}
            onChangeText={setText}
            multiline
            numberOfLines={4}
            placeholder="Describe your issue or use Gradium voice..."
          />
          <Button title="Send" onPress={sendText} />
        </View>
      </KeyboardAvoidingView>

      {/* Guest Simulator Picker Modal */}
      <Modal visible={pickerOpen} animationType="slide">
        <SafeAreaView style={styles.modalRoot}>
          <View style={styles.modalHeader}>
            <Text style={styles.modalTitle}>Simulate Guest ({guests.length})</Text>
            <Button title="Close" onPress={() => setPickerOpen(false)} />
          </View>
          <TextInput
            style={styles.searchInput}
            value={search}
            onChangeText={setSearch}
            placeholder="Search by guest name, apartment, or city..."
          />
          <FlatList
            data={filteredGuests}
            keyExtractor={(g) => g.reservation_id}
            renderItem={({ item }) => (
              <TouchableOpacity style={styles.guestItem} onPress={() => switchGuest(item)}>
                <Text style={styles.guestName}>{item.guest_name}</Text>
                <Text style={styles.guestSub}>
                  {item.unit_name} · {item.city} {item.building_part ? `(${item.building_part})` : ''}
                </Text>
                <Text style={styles.guestDates}>
                  {item.arrival_date} → {item.departure_date} · Lang: {item.preferred_language.toUpperCase()}
                </Text>
              </TouchableOpacity>
            )}
          />
        </SafeAreaView>
      </Modal>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#f8fafc' },
  flex: { flex: 1, padding: 16 },
  profileBar: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#eef2ff',
    borderColor: '#c7d2fe',
    borderWidth: 1,
    borderRadius: 10,
    padding: 12,
    marginBottom: 12,
  },
  profileName: { fontSize: 15, fontWeight: '700', color: '#1e1b4b' },
  profileMeta: { fontSize: 12, color: '#4338ca', marginTop: 2 },
  switchBtn: { fontSize: 13, fontWeight: '700', color: '#4f46e5', paddingLeft: 8 },
  chat: { flex: 1, marginBottom: 12 },
  bubble: { backgroundColor: '#fff', padding: 10, borderRadius: 8, marginBottom: 8 },
  role: { fontSize: 11, fontWeight: '700', color: '#4f46e5', marginBottom: 2 },
  row: { flexDirection: 'row', gap: 8, marginBottom: 8, alignItems: 'center' },
  input: { flex: 1, minHeight: 110, textAlignVertical: 'top', backgroundColor: '#fff', borderWidth: 1, borderColor: '#cbd5e1', borderRadius: 8, padding: 10 },
  modalRoot: { flex: 1, padding: 16, backgroundColor: '#f8fafc' },
  modalHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 },
  modalTitle: { fontSize: 18, fontWeight: '700' },
  searchInput: { backgroundColor: '#fff', borderWidth: 1, borderColor: '#cbd5e1', borderRadius: 8, padding: 10, marginBottom: 12 },
  guestItem: { backgroundColor: '#fff', padding: 12, borderRadius: 10, marginBottom: 8, borderWidth: 1, borderColor: '#e2e8f0' },
  guestName: { fontSize: 15, fontWeight: '700', color: '#0f172a' },
  guestSub: { fontSize: 13, color: '#334155', marginTop: 2 },
  guestDates: { fontSize: 11, color: '#64748b', marginTop: 2 },
});
