import asyncio
import json
import os
from fastapi import FastAPI, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from google.genai.types import (
  Content,
  Part
)
from dotenv import load_dotenv

load_dotenv()
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")

client = genai.Client(api_key=GOOGLE_API_KEY)
MODEL = "models/gemini-2.0-flash-live-001"
CONFIG = {"response_modalities": ["TEXT"]}

app = FastAPI(title="Gemini Live Text Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """
    For each connected client:
      - open Gemini Live session
      - forward text messages from browser to Gemini
      - stream Gemini's partial text back to browser
    """
    await websocket.accept()
    print("Client connected")

    tasks = set()
    try:
        async with client.aio.live.connect(model=MODEL, config=CONFIG) as session:
            async def handle_message(text: str):
                await session.send_client_content(turns=Content(role="user", parts=[Part(text=text)]))
                async for response in session.receive():
                    if response.text is not None:
                        await websocket.send_text(json.dumps({"type": "delta", "text": response.text}))

            while True:
                msg = await websocket.receive_text()
                data = json.loads(msg)
                if data["type"] == "message":
                    task = asyncio.create_task(handle_message(data["text"]))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)

    except WebSocketDisconnect as e:
        print(f"Connection closed: {e}")
    finally:
        for task in tasks:
            task.cancel()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
