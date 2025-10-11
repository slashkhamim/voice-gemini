<script lang="ts">
	import { onDestroy } from 'svelte';

	let websocket: WebSocket | null = null;
	let audioContext: AudioContext | null = null;
	let mediaStream: MediaStream | null = null;
	let scriptProcessor: ScriptProcessorNode | null = null;
	let isRecording = false;
	let status = 'Idle';

	const SEND_SAMPLE_RATE = 16000;
	const RECEIVE_SAMPLE_RATE = 24000;

	// Audio playback queue
	let audioQueue: Float32Array[] = [];
	let isPlaying = false;
	let nextPlayTime = 0;

	onDestroy(() => {
		stopConversation();
	});

	async function startConversation() {
		if (isRecording) return;
		isRecording = true;
		status = 'Connecting...';

		// Initialize AudioContext for playback
		audioContext = new AudioContext({ sampleRate: RECEIVE_SAMPLE_RATE });
		
		// Resume audio context (required by browsers)
		if (audioContext.state === 'suspended') {
			await audioContext.resume();
		}

		nextPlayTime = audioContext.currentTime;

		// Initialize WebSocket
		websocket = new WebSocket('ws://localhost:8001/ws/voice');
		websocket.binaryType = 'arraybuffer';

		websocket.onopen = () => {
			status = 'Connected. Speak now!';
			console.log('WebSocket connection established.');
			startAudioProcessing();
		};

		websocket.onmessage = async (event) => {
			// The backend sends raw 16-bit PCM audio bytes
			const newArrayBuffer = event.data.slice(0);
			const receivedData = new Int16Array(newArrayBuffer);
			const float32Array = new Float32Array(receivedData.length);
			
			// Convert to [-1.0, 1.0] range
			for (let i = 0; i < receivedData.length; i++) {
				float32Array[i] = receivedData[i] / 32768.0;
			}
			
			// Add to queue and play
			audioQueue.push(float32Array);
			if (!isPlaying) {
				playAudioQueue();
			}
		};

		websocket.onclose = () => {
			console.log('WebSocket connection closed.');
			status = 'Disconnected';
			stopAudioProcessing();
			isRecording = false;
		};

		websocket.onerror = (error) => {
			console.error('WebSocket error:', error);
			status = 'Error!';
			stopAudioProcessing();
			isRecording = false;
		};
	}

	function stopConversation() {
		if (!isRecording) return;
		isRecording = false;
		status = 'Idle';
		if (websocket) {
			websocket.close();
		}
		stopAudioProcessing();
		audioQueue = [];
		isPlaying = false;
	}

	async function startAudioProcessing() {
		try {
			// Request microphone with audio enhancements
			mediaStream = await navigator.mediaDevices.getUserMedia({ 
				audio: {
					channelCount: 1,
					sampleRate: SEND_SAMPLE_RATE,
					echoCancellation: true,
					noiseSuppression: true,
					autoGainControl: true
				}
			});

			const source = audioContext!.createMediaStreamSource(mediaStream);
			scriptProcessor = audioContext!.createScriptProcessor(4096, 1, 1);

			let lastSendTime = Date.now();
			let bytesSent = 0;
			let silenceThreshold = 0.01; // Adjust based on testing
			let silenceFrames = 0;
			const maxSilenceFrames = 3; // Skip after 3 consecutive silent frames

			scriptProcessor.onaudioprocess = (event) => {
				if (!isRecording || !websocket || websocket.readyState !== WebSocket.OPEN) return;

				const inputData = event.inputBuffer.getChannelData(0);
				
				// Simple silence detection - calculate RMS
				let sum = 0;
				for (let i = 0; i < inputData.length; i++) {
					sum += inputData[i] * inputData[i];
				}
				const rms = Math.sqrt(sum / inputData.length);
				
				// Skip if silence detected
				if (rms < silenceThreshold) {
					silenceFrames++;
					if (silenceFrames > maxSilenceFrames) {
						return; // Skip sending silent audio
					}
				} else {
					silenceFrames = 0; // Reset counter on sound
				}

				const resampledData = resample(inputData, event.inputBuffer.sampleRate, SEND_SAMPLE_RATE);
				const pcmData = to16BitPCM(resampledData);

				websocket.send(pcmData);
				
				// Log bandwidth usage
				bytesSent += pcmData.byteLength;
				const now = Date.now();
				if (now - lastSendTime > 5000) {
					const kbps = (bytesSent * 8) / ((now - lastSendTime) / 1000) / 1000;
					console.log(`Sending at ~${kbps.toFixed(1)} kbps (PCM with optimizations)`);
					bytesSent = 0;
					lastSendTime = now;
				}
			};

			source.connect(scriptProcessor);
			scriptProcessor.connect(audioContext!.destination);
		} catch (error) {
			console.error('Error starting audio processing:', error);
			status = 'Microphone access denied!';
		}
	}

	// Helper function to resample audio using linear interpolation
	function resample(input: Float32Array, fromRate: number, toRate: number) {
		if (fromRate === toRate) {
			return input;
		}
		const ratio = fromRate / toRate;
		const outputLength = Math.floor(input.length / ratio);
		const output = new Float32Array(outputLength);
		
		for (let i = 0; i < outputLength; i++) {
			const position = i * ratio;
			const before = Math.floor(position);
			const after = Math.min(before + 1, input.length - 1);
			const atPoint = position - before;
			output[i] = input[before] + (input[after] - input[before]) * atPoint;
		}
		return output;
	}

	// Helper function to convert float audio to 16-bit PCM ArrayBuffer
	function to16BitPCM(input: Float32Array) {
		const output = new Int16Array(input.length);
		for (let i = 0; i < input.length; i++) {
			const s = Math.max(-1, Math.min(1, input[i]));
			output[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
		}
		return output.buffer;
	}

	function stopAudioProcessing() {
		if (mediaStream) {
			mediaStream.getTracks().forEach((track) => track.stop());
			mediaStream = null;
		}
		if (scriptProcessor) {
			scriptProcessor.disconnect();
			scriptProcessor = null;
		}
		if (audioContext) {
			audioContext.close();
			audioContext = null;
		}
	}

	async function playAudioQueue() {
		if (!audioContext || audioQueue.length === 0) {
			isPlaying = false;
			return;
		}

		isPlaying = true;
		const float32Array = audioQueue.shift()! as Float32Array<ArrayBuffer>;

		// Create audio buffer
		const audioBuffer = audioContext.createBuffer(1, float32Array.length, RECEIVE_SAMPLE_RATE);
		audioBuffer.copyToChannel(float32Array, 0);

		// Create source
		const source = audioContext.createBufferSource();
		source.buffer = audioBuffer;
		source.connect(audioContext.destination);

		// Schedule playback
		const currentTime = audioContext.currentTime;
		const startTime = Math.max(currentTime, nextPlayTime);
		source.start(startTime);

		// Update next play time
		nextPlayTime = startTime + audioBuffer.duration;

		// When this chunk finishes, play the next one
		source.onended = () => {
			if (audioQueue.length > 0) {
				playAudioQueue();
			} else {
				isPlaying = false;
			}
		};
	}
</script>

<main>
	<h1>Real-time Voice Conversation</h1>
	<p>Status: <strong>{status}</strong></p>

	<div class="controls">
		<button on:click={startConversation} disabled={isRecording}> Start Conversation </button>
		<button on:click={stopConversation} disabled={!isRecording}> Stop Conversation </button>
	</div>
</main>

<style>
	main {
		font-family: sans-serif;
		text-align: center;
		padding: 2em;
	}
	.controls {
		margin-top: 2em;
		display: flex;
		justify-content: center;
		gap: 1em;
	}
	button {
		padding: 0.8em 1.5em;
		font-size: 1em;
		cursor: pointer;
		border: 1px solid #ccc;
		border-radius: 5px;
		background: white;
	}
	button:disabled {
		cursor: not-allowed;
		opacity: 0.6;
	}
</style>