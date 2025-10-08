import os
import io
import asyncio
import tempfile
import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from google.genai import types
import soundfile as sf
from dotenv import load_dotenv
from pydub import AudioSegment

load_dotenv()

# Read API key from environment
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
if not GOOGLE_API_KEY:
    print("ERROR: GOOGLE_API_KEY not set — set it in your environment or .env file")
    raise ValueError("GOOGLE_API_KEY environment variable is required")
else:
    # Mask the API key for logging (show only first 4 and last 4 characters)
    masked_key = GOOGLE_API_KEY[:4] + '*' * (len(GOOGLE_API_KEY) - 8) + GOOGLE_API_KEY[-4:] if len(GOOGLE_API_KEY) > 8 else '********'
    print(f"Using Google API key: {masked_key}")

# Initialize client
try:
    client = genai.Client(api_key=GOOGLE_API_KEY)
    print("Successfully initialized Google Generative AI client")
    
    # List available models to check access rights
    try:
        models = client.list_models()
        available_models = [model.name for model in models]
        print(f"Available models: {available_models}")
    except Exception as e:
        print(f"Warning: Could not list available models: {e}")
        
except Exception as e:
    print(f"ERROR: Failed to initialize Google Generative AI client: {e}")
    raise

# Use this model - note this is a preview model and might require special access
MODEL = "gemini-live-2.5-flash-preview"
print(f"Using model: {MODEL}")

# Fallback models to try if the main one fails
FALLBACK_MODELS = ["gemini-pro", "gemini-2.5-pro"]

app = FastAPI(title="Voice Gemini Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

@app.get("/")
def root():
    return {"message": "Gemini Live Voice backend running."}

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """
    Receive a single complete audio blob (binary) from the client, convert it to
    the PCM format expected by Gemini Live, send it to Gemini Live, and stream
    back Gemini's audio/text responses to the client over the same websocket.

    Protocol from client:
    - Send one binary message containing the entire recording (e.g. audio/webm bytes).
    - Server will process and stream back response bytes (audio chunks) and/or text messages.
    """
    await websocket.accept()
    print("Client connected to /ws")

    try:
        # Receive binary audio data from client (one message)
        message = await websocket.receive()
        if "bytes" in message:
            data = message["bytes"]
        elif "text" in message:
            # If client sent base64 or other text, respond error
            await websocket.send_text("Expected binary audio, got text.")
            await websocket.close()
            return
        else:
            await websocket.send_text("No audio data received.")
            await websocket.close()
            return

        print(f"Received audio from client: {len(data)} bytes")

        # Process WebM audio data from client
        print(f"Received {len(data)} bytes of WebM audio data")
        
        # We need to save the WebM data to a temp file for pydub to process it
        try:
            # Create a temporary file for the WebM data
            with tempfile.NamedTemporaryFile(suffix='.webm', delete=False) as temp_webm:
                temp_webm.write(data)
                temp_webm_path = temp_webm.name
            
            print(f"Saved WebM data to temporary file: {temp_webm_path}")
            
            # Convert WebM to audio using pydub
            audio = AudioSegment.from_file(temp_webm_path, format="webm")
            
            # Convert to mono and resample to 16kHz
            audio = audio.set_channels(1).set_frame_rate(16000)
            
            # Convert to numpy array for further processing
            samples = np.array(audio.get_array_of_samples())
            y = samples.astype(np.float32) / 32768.0  # Convert to float32 in range [-1.0, 1.0]
            
            print(f"Successfully converted WebM to PCM data: {len(y)} samples at 16kHz")
            
            # Clean up the temporary file
            os.unlink(temp_webm_path)
            
        except Exception as e:
            error_msg = f"Error processing WebM audio on server: {e}"
            print(error_msg)
            await websocket.send_text(error_msg)
            await websocket.close()
            return

        pcm_buffer = io.BytesIO()
        sf.write(pcm_buffer, y, 16000, format="RAW", subtype="PCM_16")
        pcm_buffer.seek(0)
        audio_bytes = pcm_buffer.read()

        # Prepare Gemini Live config (request audio response)
        config = {
            "response_modalities": ["AUDIO"],
            "system_instruction": "You are a helpful assistant and answer in a friendly tone.",
        }

        print("About to connect to Gemini Live API...")
        try:
            # Connect to Gemini Live asynchronously and send audio bytes
            async with client.aio.live.connect(model=MODEL, config=config) as session:
                print("Connected to Gemini Live API successfully")
                # Send the audio as a single realtime input
                print("Sending audio data to Gemini API...")
                await session.send_realtime_input(
                    audio=types.Blob(data=audio_bytes, mime_type="audio/pcm;rate=16000")
                )
                print("Audio data sent successfully, waiting for responses...")

                # Set a timeout for waiting for responses
                try:
                    # Stream responses from Gemini and forward them to the websocket client
                    response_received = False
                    
                    # Using wait_for instead of timeout (compatible with Python < 3.11)
                    async def process_responses():
                        nonlocal response_received
                        async for response in session.receive():
                            response_received = True
                            print(f"Received response from Gemini API: {type(response)}")
                            
                            # If model sends audio bytes, forward as binary
                            if response.data is not None:
                                print(f"Response contains audio data: {len(response.data)} bytes")
                                try:
                                    await websocket.send_bytes(response.data)
                                except Exception as e:
                                    print(f"Error sending audio bytes: {e}")
                                    await websocket.send_text("Failed to forward audio chunk.")
                                    break

                            # If model sends textual parts, forward as text messages
                            if getattr(response, "server_content", None) and getattr(response.server_content, "model_turn", None):
                                print("Response contains text content")
                                try:
                                    parts = response.server_content.model_turn.parts
                                    for part in parts:
                                        if getattr(part, "text", None):
                                            print(f"Sending text response: {part.text[:50]}...")
                                            await websocket.send_text(part.text)
                                except Exception as e:
                                    print(f"Error processing text response: {e}")
                    
                    # Use asyncio.wait_for instead of asyncio.timeout
                    try:
                        await asyncio.wait_for(process_responses(), timeout=30)  # 30 second timeout
                        print("Finished processing all responses")
                    except asyncio.TimeoutError:
                        if not response_received:
                            print("Timeout waiting for first response from Gemini API")
                            await websocket.send_text("No response received from Gemini API (timeout)")
                        else:
                            print("Timeout occurred but some responses were received")
                            # This is OK since we already got some responses
                except Exception as e:
                    print(f"Error in response processing: {e}")
                    if not response_received:
                        await websocket.send_text(f"Error receiving responses: {e}")
                        return
            
        except Exception as e:
            error_msg = f"Error connecting to Gemini Live API: {e}"
            print(error_msg)
            await websocket.send_text(error_msg)
            await websocket.close()
            return

        # Signal end of response
        await websocket.send_text("<<END_OF_RESPONSE>>")
        await websocket.close()

    except WebSocketDisconnect:
        print("Client disconnected.")
    except Exception as exc:
        print("Error in websocket handler:", exc)
        try:
            await websocket.send_text(f"ERROR: {exc}")
        except Exception:
            pass
        try:
            await websocket.close()
        except Exception:
            pass

if __name__ == "__main__":
    import uvicorn
    print("Starting Gemini Live Voice backend server...")
    uvicorn.run(app, host="0.0.0.0", port=8000)
