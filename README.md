# One-click AI Avatar Video App

Topic → Claude writes a Burmese script → avatar API makes the talking video → subtitles burned in with ffmpeg → mp4.

## Run
1. Install Python 3.10+ and **ffmpeg** (with libass), plus the font "Noto Sans Myanmar" so Burmese subtitles render.
2. `pip install -r requirements.txt`
3. `cp .env.example .env` and fill it in.
   - Start with `PROVIDER=mock` to test the whole flow (placeholder video, no avatar API needed).
   - For real avatars: `PROVIDER=heygen` plus `HEYGEN_API_KEY`, `HEYGEN_AVATAR_ID`, `HEYGEN_VOICE_ID`.
4. `uvicorn main:app --reload` then open http://localhost:8000

## Important to check
- **Burmese speech**: confirm your avatar provider's voices can speak Burmese. If not, generate the audio with a Burmese TTS and send it as audio to the provider (change `provider_heygen`).
- Check the provider's current API docs and pricing; endpoints and plans change.
- Only use stock avatars or the user's own avatar. Don't clone a real person's face or voice without their consent.
- `JOBS` is stored in memory and lost on restart; use a database and a task queue (Celery/RQ) before going public.
- Add login, rate limits and a spending cap, since every video costs API credits.

## Files
- `main.py` backend: script, provider, subtitles, jobs
- `index.html` the web page
- `Dockerfile`, `render.yaml` for deploying to Render

## Deploy online (Render)
1. Put `main.py`, `index.html`, `requirements.txt`, `Dockerfile`, `render.yaml` in a GitHub repo.
2. On render.com: New > Blueprint (or Web Service, Docker) > pick the repo.
3. Set env vars: `ACCESS_CODE` (anything you choose), `ANTHROPIC_API_KEY`, and for real avatars `PROVIDER=heygen` + HeyGen keys.
4. Open the `https://...onrender.com` link. Free instances sleep when idle (first load is slow) and files are wiped on restart.
