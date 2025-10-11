import asyncio
import os
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from google.genai import types
from google.genai.types import LiveConnectConfig, SpeechConfig, VoiceConfig, ThinkingConfig
from dotenv import load_dotenv
from datetime import datetime

load_dotenv()

# Configuration
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
if not GOOGLE_API_KEY:
    raise ValueError("GOOGLE_API_KEY environment variable not set!")

client = genai.Client(api_key=GOOGLE_API_KEY, http_options={"api_version": "v1alpha"})

MODEL = "gemini-2.5-flash-native-audio-preview-09-2025"

# Gemini Live client configuration
SEND_SAMPLE_RATE = 16000

CONFIG = LiveConnectConfig(
    response_modalities=["AUDIO"],
    speech_config=SpeechConfig(
        voice_config=VoiceConfig(
            prebuilt_voice_config={"voice_name": "Charon"}
        )
    ),
    thinking_config=ThinkingConfig(
        thinking_budget=0,
    )
)

# Initialize FastAPI app
app = FastAPI(title="Gemini Live Voice Backend")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.websocket("/ws/voice")
async def websocket_endpoint(websocket: WebSocket):
    """
    Handles a WebSocket connection for a real-time voice chat session with Gemini.
    """
    await websocket.accept()
    print("Client connected to voice endpoint")

    # Event to signal when to stop
    stop_event = asyncio.Event()

    try:
        async with client.aio.live.connect(model=MODEL, config=CONFIG) as session:
            print("Gemini Live session started")

            async def receive_from_client():
                """Receive audio from WebSocket client and send to Gemini"""
                try:
                    while not stop_event.is_set():
                        audio_bytes = await websocket.receive_bytes()
                        await session.send_realtime_input(
                            audio=types.Blob(
                                data=audio_bytes, 
                                mime_type=f"audio/pcm;rate={SEND_SAMPLE_RATE}"
                            )
                        )
                        print(f"{datetime.now()} Sending audio to gemini with size {len(audio_bytes)} bytes")
                except WebSocketDisconnect:
                    print("Client disconnected (receive side)")
                    stop_event.set()
                except Exception as e:
                    print(f"Error receiving from client: {e}")
                    stop_event.set()

            async def send_to_client():
                """Receive audio from Gemini and send to WebSocket client"""
                try:
                    while not stop_event.is_set():
                        async for response in session.receive():
                            if stop_event.is_set():
                                break
                            if response.data:
                                print(f"{datetime.now()} Sending audio to client with size {len(response.data)} bytes")
                                await websocket.send_bytes(response.data)
                except WebSocketDisconnect:
                    print("Client disconnected (send side)")
                    stop_event.set()
                except Exception as e:
                    print(f"Error sending to client: {e}")
                    stop_event.set()

            # Create tasks
            receive_task = asyncio.create_task(receive_from_client())
            send_task = asyncio.create_task(send_to_client())

            # Wait for either task to signal stop
            await stop_event.wait()
            
            # Cancel any remaining tasks
            receive_task.cancel()
            send_task.cancel()
            
            # Wait for tasks to finish cancelling
            await asyncio.gather(receive_task, send_task, return_exceptions=True)

    except WebSocketDisconnect:
        print("Client disconnected gracefully.")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)