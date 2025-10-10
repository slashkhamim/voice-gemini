<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { browser } from '$app/environment';

  let socket: WebSocket | null = null;
  let connected = false;
  let input = '';
  let messages: { role: 'user' | 'gemini'; text: string }[] = [];
  let currentGeminiMessage = '';
  let sessionId = '';

  // Generate or get session ID
  function getSessionId() {
    if (browser) {
      // Check if we have a session ID in localStorage
      let storedSessionId = localStorage.getItem('gemini-session-id');
      if (!storedSessionId) {
        // Generate a new random ID if we don't have one
        storedSessionId = 'session-' + Math.random().toString(36).substring(2, 15);
        localStorage.setItem('gemini-session-id', storedSessionId);
      }
      return storedSessionId;
    }
    return 'default-session';
  }

  function connect() {
    sessionId = getSessionId();
    socket = new WebSocket(`ws://localhost:8000/ws?session_id=${sessionId}`);

    socket.onopen = () => {
      connected = true;
      console.log(`✅ Connected to Gemini Live with session: ${sessionId}`);
    };

    socket.onclose = () => {
      connected = false;
      console.log('❌ Disconnected');
    };

    socket.onmessage = (event) => {
      const data = JSON.parse(event.data);

      if (data.type === 'delta') {
        currentGeminiMessage += data.text;
      } else if (data.type === 'done') {
        messages.push({ role: 'gemini', text: currentGeminiMessage });
        currentGeminiMessage = '';
      }
    };
  }

  function sendMessage() {
    if (!input.trim() || !connected) return;
    const text = input.trim();
    messages.push({ role: 'user', text });
    socket?.send(JSON.stringify({ type: 'message', text }));
    input = '';
  }

  onMount(() => {
    connect();
  });
  onDestroy(() => socket?.close());
</script>

<main class="flex flex-col items-center justify-center min-h-screen bg-gray-100 p-6">
  <div class="w-full max-w-lg bg-white rounded-2xl shadow-lg flex flex-col overflow-hidden">
    <div class="bg-purple-600 text-white p-3 text-center font-semibold">
      ⚡ Gemini Live Text Chat
    </div>

    <div class="flex-1 overflow-y-auto p-4 space-y-3">
      {#each messages as m}
        <div class={`p-3 rounded-xl max-w-[80%] ${
          m.role === 'user'
            ? 'bg-blue-500 text-white self-end ml-auto'
            : 'bg-gray-200 text-gray-800 self-start'
        }`}>
          {m.text}
        </div>
      {/each}

      {#if currentGeminiMessage}
        <div class="p-3 rounded-xl bg-gray-200 text-gray-800 self-start max-w-[80%]">
          {currentGeminiMessage}
          <span class="animate-pulse">▍</span>
        </div>
      {/if}
    </div>

    <form
      class="flex border-t border-gray-300"
      on:submit|preventDefault={sendMessage}
    >
      <input
        bind:value={input}
        placeholder="Type a message..."
        class="flex-1 p-3 focus:outline-none"
      />
      <button
        type="submit"
        class="bg-purple-600 text-white px-4 py-2 m-2 rounded-xl disabled:opacity-50"
        disabled={!connected || !input.trim()}
      >
        Send
      </button>
    </form>
  </div>
</main>

<style>
  main {
    font-family: system-ui, sans-serif;
  }
</style>
