<script lang="ts">
  import { onDestroy } from 'svelte';

  let socket: WebSocket | null = null;
  let micStream: MediaStream | null = null;
  let audioContext: AudioContext;
  let processor: ScriptProcessorNode;
  let source: MediaStreamAudioSourceNode;
  let isRecording = false;
  let status = 'Idle...';
  let geminiAudioUrl: string | null = null;
  let audioBuffers: Uint8Array[] = [];

  async function startRecording() {
    if (isRecording) return;

    micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    audioContext = new AudioContext({ sampleRate: 16000 }); // Gemini expects 16kHz
    source = audioContext.createMediaStreamSource(micStream);
    processor = audioContext.createScriptProcessor(4096, 1, 1);
    socket = new WebSocket('ws://localhost:8000/ws');
    socket.binaryType = 'arraybuffer';
    audioBuffers = [];
    status = 'Connecting...';

    socket.onopen = () => {
      console.log('Connected to Gemini backend');
      status = 'Recording...';
      source.connect(processor);
      processor.connect(audioContext.destination);

      processor.onaudioprocess = (e) => {
        const input = e.inputBuffer.getChannelData(0);
        const pcm16 = floatTo16BitPCM(input);
        socket?.send(pcm16);
      };
      isRecording = true;
    };

    socket.onmessage = (event) => {
      if (typeof event.data === 'string') {
        status = event.data;
      } else if (event.data instanceof ArrayBuffer) {
        audioBuffers.push(new Uint8Array(event.data));
      }
    };

    socket.onclose = () => {
      console.log('Socket closed.');
      if (audioBuffers.length > 0) {
        const merged = mergeAudioBuffers(audioBuffers);
        const wavBlob = buildWavFromPCM(merged, 24000); // Gemini outputs 24kHz
        geminiAudioUrl = URL.createObjectURL(wavBlob);
      }
      isRecording = false;
      status = 'Idle...';
    };
  }

  function stopRecording() {
    if (!isRecording) return;
    processor.disconnect();
    source.disconnect();
    micStream?.getTracks().forEach((t) => t.stop());
    socket?.close();
    isRecording = false;
    status = 'Processing response...';
  }

  // Convert Float32Array → 16-bit PCM
  function floatTo16BitPCM(float32Array: Float32Array): ArrayBuffer {
    const buffer = new ArrayBuffer(float32Array.length * 2);
    const view = new DataView(buffer);
    let offset = 0;
    for (let i = 0; i < float32Array.length; i++, offset += 2) {
      let s = Math.max(-1, Math.min(1, float32Array[i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
    return buffer;
  }

  function mergeAudioBuffers(buffers: Uint8Array[]): Uint8Array {
    const totalLength = buffers.reduce((acc, b) => acc + b.length, 0);
    const merged = new Uint8Array(totalLength);
    let offset = 0;
    for (const b of buffers) {
      merged.set(b, offset);
      offset += b.length;
    }
    return merged;
  }

  function buildWavFromPCM(pcm: Uint8Array, sampleRate: number): Blob {
    const buffer = new ArrayBuffer(44 + pcm.length);
    const view = new DataView(buffer);
    writeString(view, 0, 'RIFF');
    view.setUint32(4, 36 + pcm.length, true);
    writeString(view, 8, 'WAVE');
    writeString(view, 12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeString(view, 36, 'data');
    view.setUint32(40, pcm.length, true);
    new Uint8Array(buffer, 44).set(pcm);
    return new Blob([new Uint8Array(buffer)], { type: 'audio/wav' });
  }

  function writeString(view: DataView, offset: number, str: string) {
    for (let i = 0; i < str.length; i++) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  }

  onDestroy(() => {
    socket?.close();
    micStream?.getTracks().forEach((t) => t.stop());
  });
</script>

<main class="p-8 text-center">
  <h1 class="text-2xl mb-4">🎙️ Gemini Live Voice Chat</h1>

  {#if !isRecording}
    <button class="bg-green-600 text-white px-4 py-2 rounded" on:click={startRecording}>
      Start Recording
    </button>
  {:else}
    <button class="bg-red-600 text-white px-4 py-2 rounded" on:click={stopRecording}>
      Stop Recording
    </button>
  {/if}

  <p class="mt-4">{status}</p>

  {#if geminiAudioUrl}
    <div class="mt-6">
      <audio controls src={geminiAudioUrl}></audio>
      <p class="text-sm text-gray-500">Gemini’s response</p>
    </div>
  {/if}
</main>
