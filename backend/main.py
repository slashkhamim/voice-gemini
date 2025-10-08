import os
import io
import tempfile
import base64
import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from google.genai import types
import soundfile as sf
from dotenv import load_dotenv
from pydub import AudioSegment
from gtts import gTTS
from langdetect import detect

load_dotenv()

# Read API key from environment
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
INPUT_VOICE_MIME_TYPE = os.getenv("INPUT_VOICE_MIME_TYPE", "audio/webm")

if not GOOGLE_API_KEY:
    print("ERROR: GOOGLE_API_KEY not set — set it in your environment or .env file")
    raise ValueError("GOOGLE_API_KEY environment variable is required")
else:
    # Mask the API key for logging
    masked_key = GOOGLE_API_KEY[:4] + '*' * (len(GOOGLE_API_KEY) - 8) + GOOGLE_API_KEY[-4:] if len(GOOGLE_API_KEY) > 8 else '********'
    print(f"Using Google API key: {masked_key}")

# Initialize client
try:
    client = genai.Client(api_key=GOOGLE_API_KEY)
    print("Successfully initialized Google Generative AI client")
    
    # List available models
    try:
        models = client.models.list()
        available_models = [model.name for model in models]
        print(f"Available models: {available_models[:5]}...")  # Show first 5
    except Exception as e:
        print(f"Warning: Could not list available models: {e}")
        
except Exception as e:
    print(f"ERROR: Failed to initialize Google Generative AI client: {e}")
    raise

# Use Gemini 1.5 Flash which supports audio input/output
MODEL = "gemini-2.5-flash"
print(f"Using model: {MODEL}")

app = FastAPI(title="Voice Gemini Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

def _convert_webm_to_wav(data: bytes) -> bytes:
    """
    Convert WebM audio to WAV format for Gemini API.
    """
    try:
        # Save WebM to temp file
        with tempfile.NamedTemporaryFile(suffix='.webm', delete=False) as temp_webm:
            temp_webm.write(data)
            temp_webm_path = temp_webm.name
            
            print(f"Saved WebM data to temporary file: {temp_webm_path}")
            
            # Convert WebM to WAV format for Gemini
            audio = AudioSegment.from_file(temp_webm_path, format="webm")
            
            # Convert to mono and appropriate sample rate
            audio = audio.set_channels(1).set_frame_rate(24000)
            
            # Save as WAV in memory
            wav_buffer = io.BytesIO()
            audio.export(wav_buffer, format="wav")
            wav_buffer.seek(0)
            audio_bytes = wav_buffer.read()
            
            # Calculate duration
            duration = len(audio) / 1000.0  # pydub works in milliseconds
            print(f"Converted audio: {len(audio_bytes)} bytes, duration: {duration:.2f}s")
            
            # Clean up temp file
            os.unlink(temp_webm_path)
            
            return audio_bytes
    except Exception as e:
        error_msg = f"Error processing audio: {e}"
        print(error_msg)
        return None

@app.get("/")
def root():
    return {"message": "Gemini Voice backend running (batch mode)."}

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """
    Receive audio from client, send to Gemini API with audio input,
    get text response, convert to speech, and send back audio.
    """
    await websocket.accept()
    print("Client connected to /ws")

    try:
        # Receive binary audio data from client
        message = await websocket.receive()
        if "bytes" in message:
            data = message["bytes"]
        elif "text" in message:
            await websocket.send_text("Expected binary audio, got text.")
            await websocket.close()
            return
        else:
            await websocket.send_text("No audio data received.")
            await websocket.close()
            return

        print(f"Received audio from client: {len(data)} bytes")

        if INPUT_VOICE_MIME_TYPE == "audio/wav":
            audio_bytes = _convert_webm_to_wav(data)
        else:
            audio_bytes = data

        # Send audio to Gemini API
        try:
            print("Sending request to Gemini API...")
            
            # Create audio part for Gemini
            audio_part = types.Part.from_bytes(
                data=audio_bytes,
                mime_type="audio/wav"
            )
            
            # Generate content with audio input
            response = await client.aio.models.generate_content(
                model=MODEL,
                contents=[
                    types.Content(
                        role="user",
                        parts=[audio_part]
                    )
                ],
                config=types.GenerateContentConfig(
                    system_instruction="You are a helpful voice assistant. Listen to the user's audio and provide a helpful response. Keep responses conversational and concise.",
                    temperature=0.7,
                )
            )
            
            print("Received response from Gemini API")
            
            # Extract text from response
            if response.text:
                response_text = response.text
                print(f"Response text: {response_text[:100]}...")
                
                # Send text back to client first
                await websocket.send_text(f"TEXT: {response_text}")
                
                # Convert text to speech
                try:
                    print("Converting text to speech...")
                    
                    # Auto-detect language from response text
                    try:
                        detected_lang = detect(response_text)
                        print(f"Detected language: {detected_lang}")
                    except:
                        detected_lang = 'en'  # Default to English if detection fails
                        print("Language detection failed, defaulting to English")
                    
                    # Create TTS audio with detected language
                    tts = gTTS(text=response_text, lang=detected_lang, slow=False)
                    
                    # Save to temporary file
                    with tempfile.NamedTemporaryFile(suffix='.mp3', delete=False) as temp_tts:
                        temp_tts_path = temp_tts.name
                    
                    tts.save(temp_tts_path)
                    print(f"TTS audio saved to: {temp_tts_path}")
                    
                    # Convert MP3 to audio format and send as bytes
                    tts_audio = AudioSegment.from_mp3(temp_tts_path)
                    
                    # Convert to WAV format for consistent playback
                    tts_wav_buffer = io.BytesIO()
                    tts_audio.export(tts_wav_buffer, format="wav")
                    tts_wav_buffer.seek(0)
                    tts_audio_bytes = tts_wav_buffer.read()
                    
                    print(f"Sending {len(tts_audio_bytes)} bytes of audio response")
                    await websocket.send_bytes(tts_audio_bytes)
                    
                    # Clean up temp file
                    os.unlink(temp_tts_path)
                    
                except Exception as tts_error:
                    print(f"Error in TTS conversion: {tts_error}")
                    await websocket.send_text(f"TTS Error: {tts_error}")
                
            else:
                await websocket.send_text("No response generated from the model.")
                
        except Exception as e:
            error_msg = f"Error calling Gemini API: {e}"
            print(error_msg)
            await websocket.send_text(error_msg)
            await websocket.close()
            return

        # Signal end of response
        await websocket.send_text("<<END_OF_RESPONSE>>")
        await websocket.close()
        print("Request completed successfully")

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
    print("Starting Gemini Voice backend server...")
    uvicorn.run(app, host="0.0.0.0", port=8000)