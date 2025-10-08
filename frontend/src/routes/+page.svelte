<script lang="ts">
  import { onDestroy } from 'svelte';

  let mediaRecorder: MediaRecorder | null = null;
  let micStream: MediaStream | null = null;
  let audioChunks: Blob[] = [];
  let isRecording = false;
  let geminiAudioUrl: string | null = null;
  let socket: WebSocket | null = null;
  let status = 'Idle...';
  let messageSentTime = new Date();

  async function startRecording() {
    try {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaRecorder = new MediaRecorder(micStream, { mimeType: 'audio/webm' });
      audioChunks = [];
      status = 'Recording...';
      isRecording = true;

      mediaRecorder.ondataavailable = (e: BlobEvent) => {
        if (e.data.size > 0) {
          audioChunks.push(e.data);
        }
      };

      mediaRecorder.onstop = async () => {
        const blob = new Blob(audioChunks, { type: 'audio/webm' });
        status = 'Sending to Gemini...';
        await sendToGemini(blob);
        messageSentTime = new Date();
      };

      mediaRecorder.start();
    } catch (err) {
      alert('Mic access denied.');
      console.error(err);
    }
  }

  function stopRecording() {
    if (mediaRecorder && isRecording) {
      mediaRecorder.stop();
      isRecording = false;
      status = 'Processing...';
    }
    if (micStream) {
      micStream.getTracks().forEach((t) => t.stop());
    }
  }

  async function sendToGemini(blob: Blob) {
    socket = new WebSocket('ws://localhost:8000/ws');
    socket.binaryType = 'arraybuffer';

    let audioBuffers: Uint8Array[] = [];

    socket.onopen = () => {
      blob.arrayBuffer().then((buffer) => socket?.send(buffer));
    };

    socket.onmessage = (event) => {
      if (typeof event.data === 'string') {
        if (event.data === '<<END_OF_RESPONSE>>') {
          // finished. create playable blob if we have audio bytes
          if (audioBuffers.length > 0) {
            const merged = mergeAudioBuffers(audioBuffers);
            const wavBlob = buildWavFromPCM(merged, 24000); // Gemini returns 24kHz PCM
            geminiAudioUrl = URL.createObjectURL(wavBlob);
            const responseTime = new Date().getTime() - messageSentTime.getTime();
            status = `Gemini responded in ${responseTime}ms 🎧`;
          } else {
            status = 'Gemini responded with text or no audio.';
          }
          socket?.close();
        } else {
          status = event.data;
        }
      } else if (event.data instanceof ArrayBuffer) {
        audioBuffers.push(new Uint8Array(event.data));
      }
    };

    socket.onclose = () => {
      console.log('WebSocket closed.');
    };
  }

  // Build a WAV file from raw PCM bytes (signed 16-bit little-endian)
  function buildWavFromPCM(pcm: Uint8Array, sampleRate: number): Blob {
    const buffer = new ArrayBuffer(44 + pcm.length);
    const view = new DataView(buffer);

    /* RIFF identifier */
    writeString(view, 0, 'RIFF');
    /* file length */
    view.setUint32(4, 36 + pcm.length, true);
    /* RIFF type */
    writeString(view, 8, 'WAVE');
    /* format chunk identifier */
    writeString(view, 12, 'fmt ');
    /* format chunk length */
    view.setUint32(16, 16, true);
    /* sample format (raw) */
    view.setUint16(20, 1, true);
    /* channel count */
    view.setUint16(22, 1, true);
    /* sample rate */
    view.setUint32(24, sampleRate, true);
    /* byte rate (sampleRate * blockAlign) */
    view.setUint32(28, sampleRate * 2, true);
    /* block align (channelCount * bytesPerSample) */
    view.setUint16(32, 2, true);
    /* bits per sample */
    view.setUint16(34, 16, true);
    /* data chunk identifier */
    writeString(view, 36, 'data');
    /* data chunk length */
    view.setUint32(40, pcm.length, true);

    // Copy PCM data into the buffer
    const pcmView = new Uint8Array(buffer, 44);
    pcmView.set(pcm);
    
    // Create a blob from the buffer containing both header and PCM data
    return new Blob([new Uint8Array(buffer)], { type: 'audio/wav' });
  }

  function writeString(view: DataView, offset: number, str: string) {
    for (let i = 0; i < str.length; i++) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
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

  onDestroy(() => {
    socket?.close();
    if (micStream) micStream.getTracks().forEach((t) => t.stop());
  });
</script>

<main class="p-8 text-center">
  <h1 class="text-2xl mb-4">🎙️ Svelte + Gemini Live Voice Chat</h1>

  {#if !isRecording}
    <button
      class="bg-green-600 text-white px-4 py-2 rounded"
      on:click={startRecording}
    >
      Start Recording
    </button>
  {:else}
    <button
      class="bg-red-600 text-white px-4 py-2 rounded"
      on:click={stopRecording}
    >
      Stop Recording
    </button>
  {/if}

  <p class="mt-4">{status}</p>

  {#if geminiAudioUrl}
    <div class="mt-6">
      <audio controls src={geminiAudioUrl}></audio>
      <p class="text-sm text-gray-500">Gemini's voice response</p>
    </div>
  {/if}
</main>
