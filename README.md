# VERITAS — Local demo

The existing Python research engine and Manus frontend (from `niharkharvi456/new-project`) are integrated in this repository. The frontend calls FastAPI directly; it does not use the former managed AI server.

## Backend (terminal 1, on the laptop running LM Studio)

```powershell
cd veritas-research
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` locally with Tavily, Firecrawl and ElevenLabs credentials; never commit it. Start LM Studio's local server with `qwen2.5-coder-7b-instruct` loaded, then run:

```powershell
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/docs and try `/api/analyze`. The classifier teammate must provide the actual inference endpoint; set `NLP_API_URL` to its full URL. Expected JSON request: `{"text":"claim"}`. Expected response: `{"label":"real","fake_probability":0.1,"real_probability":0.9,"confidence":0.9,"inference_latency_ms":12}`. These values are examples of the schema, not measured metrics. Without a valid model response VERITAS reports null probabilities and a limitation.

## Frontend (terminal 2)

```powershell
cd frontend
pnpm install --frozen-lockfile
pnpm dev:static
```

Open http://localhost:3000. If necessary configure `VITE_VERITAS_API_URL` in `frontend/.env.local` (defaults to `http://127.0.0.1:8000`). Keep the backend and LM Studio on the same computer for judging; never publicly expose the unauthenticated local model.

Uploads: PNG/JPEG/WebP up to 10 MB; MP4/MOV/WebM up to 100 MB and 60 seconds. Video speech uses ElevenLabs Scribe via FFmpeg audio extraction; image OCR uses EasyOCR, which may download model weights on first use. History is stored in the browser. Existing example investigations are illustrative, not live results. Model comparisons are disabled until a real benchmark backend is configured.
