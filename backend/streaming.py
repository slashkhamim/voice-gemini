import os
import asyncio
import base64
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from dotenv import load_dotenv

load_dotenv()

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
if not GOOGLE_API_KEY:
    raise ValueError("❌ GOOGLE_API_KEY not set in environment")

client = genai.Client(
    api_key=GOOGLE_API_KEY,
    http_options={"api_version": "v1beta"},
)

MODEL = "models/gemini-2.5-flash-preview-native-audio-dialog"

app = FastAPI(title="Gemini Voice Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)


@app.get("/")
def root():
    return {"status": "Gemini Live Voice backend is running"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    print("🎧 WebSocket connected: streaming PCM audio")

    try:
        async with client.aio.live.connect(
            model=MODEL,
            config={"response_modalities": ["AUDIO", "TEXT"]},
        ) as session:

            async def receive_audio():
                while True:
                    data = await websocket.receive_bytes()
                    await session.send(
                        input={
                            "data": base64.b64encode(data).decode("utf-8"),
                            "mime_type": "audio/raw;encoding=pcm_s16le;rate=16000;channels=1",
                        }
                    )

            async def relay_responses():
                async for response in session.receive():
                    if response.text:
                        await websocket.send_text(response.text)
                    elif response.data:
                        await websocket.send_bytes(response.data)

            await asyncio.gather(receive_audio(), relay_responses())

    except WebSocketDisconnect:
        print("❌ WebSocket disconnected")
    except Exception as e:
        print(f"💥 Error: {e}")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
