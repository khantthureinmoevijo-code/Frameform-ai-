"""One-click AI avatar video app: topic -> script -> avatar video -> subtitles -> mp4."""
import os, re, uuid, time, subprocess
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

load_dotenv()
PROVIDER = os.getenv("PROVIDER", "mock")
OUT = Path("outputs"); OUT.mkdir(exist_ok=True)
ACCESS_CODE = os.getenv("ACCESS_CODE", "")  # protects your API credits on a public URL
JOBS: dict[str, dict] = {}  # in-memory; use a database for production

app = FastAPI()


class Req(BaseModel):
    topic: str
    seconds: int = 45                  # target length
    orientation: str = "vertical"      # vertical (9:16) | horizontal (16:9)
    avatar_id: str | None = None
    voice_id: str | None = None
    subtitles: bool = True


# ---------- 1. Script (Claude) ----------
def write_script(topic: str, seconds: int) -> str:
    if not os.getenv("ANTHROPIC_API_KEY"):
        return f"မင်္ဂလာပါ။ ဒီနေ့ {topic} အကြောင်း ပြောပြပါမယ်။ ဒါဟာ စမ်းသပ်ရန် script ဖြစ်ပါတယ်။"
    from anthropic import Anthropic
    words = max(40, seconds * 2)  # rough speaking pace for Burmese
    msg = Anthropic().messages.create(
        model=os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5"),
        max_tokens=1500,
        messages=[{"role": "user", "content":
            f"မြန်မာလို စကားပြော ဗီဒီယိုအတွက် script ရေးပေးပါ။ ခေါင်းစဉ်: {topic}\n"
            f"အရှည်: စကားလုံး ၈၀ ဝန်းကျင် ({seconds} စက္ကန့်ခန့်)။ ပထမစာကြောင်းမှာ စိတ်ဝင်စားစရာ hook ထည့်ပါ။ "
            f"ပြောမယ့်စာသားသာ ပြန်ပေးပါ။ ခေါင်းစဉ်၊ ကွင်းစကွင်းပိတ်၊ emoji မထည့်ပါနဲ့။ "
            f"စာကြောင်းတိုတို ပြောရလွယ်အောင် ရေးပါ။"}],
    )
    return msg.content[0].text.strip()


# ---------- 2. Avatar video providers ----------
def size(orientation: str) -> tuple[int, int]:
    return (720, 1280) if orientation == "vertical" else (1280, 720)


def provider_mock(script, req, dest: Path):
    w, h = size(req.orientation)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=0x23304a:s={w}x{h}:d=8",
                    "-f", "lavfi", "-i", "sine=frequency=330:duration=8",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(dest)],
                   check=True, capture_output=True)


def provider_heygen(script, req, dest: Path):
    key = os.environ["HEYGEN_API_KEY"]
    w, h = size(req.orientation)
    body = {"video_inputs": [{
        "character": {"type": "avatar", "avatar_id": req.avatar_id or os.environ["HEYGEN_AVATAR_ID"],
                      "avatar_style": "normal"},
        "voice": {"type": "text", "input_text": script,
                  "voice_id": req.voice_id or os.environ["HEYGEN_VOICE_ID"]},
    }], "dimension": {"width": w, "height": h}}
    hdr = {"X-Api-Key": key, "Content-Type": "application/json"}
    with httpx.Client(timeout=60) as c:
        r = c.post("https://api.heygen.com/v2/video/generate", json=body, headers=hdr)
        r.raise_for_status()
        vid = r.json()["data"]["video_id"]
        for _ in range(120):  # up to ~10 min
            time.sleep(5)
            s = c.get("https://api.heygen.com/v1/video_status.get", params={"video_id": vid}, headers=hdr).json()["data"]
            if s["status"] == "completed":
                dest.write_bytes(c.get(s["video_url"], follow_redirects=True).content)
                return
            if s["status"] == "failed":
                raise RuntimeError(f"HeyGen failed: {s.get('error')}")
        raise RuntimeError("HeyGen timed out")


PROVIDERS = {"mock": provider_mock, "heygen": provider_heygen}


# ---------- 3. Subtitles + final render ----------
def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def to_srt(script: str, total: float) -> str:
    parts = [p.strip() for p in re.split(r"(?<=[။!?\.])\s*", script) if p.strip()]
    weight = sum(len(p) for p in parts) or 1
    t, lines = 0.0, []
    ts = lambda x: f"{int(x//3600):02}:{int(x%3600//60):02}:{int(x%60):02},{int(x%1*1000):03}"
    for i, p in enumerate(parts, 1):
        d = total * len(p) / weight
        lines.append(f"{i}\n{ts(t)} --> {ts(t + d)}\n{p}\n")
        t += d
    return "\n".join(lines)


def burn_subtitles(raw: Path, script: str, final: Path):
    srt = raw.with_suffix(".srt")
    srt.write_text(to_srt(script, duration(raw)), encoding="utf-8")
    style = "FontName=Noto Sans Myanmar,FontSize=16,Outline=2,MarginV=60,Alignment=2"
    subprocess.run(["ffmpeg", "-y", "-i", raw.name, "-vf", f"subtitles={srt.name}:force_style='{style}'",
                    "-c:a", "copy", final.name], check=True, capture_output=True, cwd=raw.parent)


# ---------- Job runner ----------
def run_job(job_id: str, req: Req):
    job = JOBS[job_id]
    d = OUT / job_id; d.mkdir(exist_ok=True)
    try:
        job["status"] = "writing"
        job["script"] = script = write_script(req.topic, req.seconds)
        job["status"] = "rendering"
        raw = d / "raw.mp4"
        PROVIDERS[PROVIDER](script, req, raw)
        final = d / "final.mp4"
        if req.subtitles:
            job["status"] = "subtitles"
            burn_subtitles(raw, script, final)
        else:
            raw.rename(final)
        job["status"] = "done"
    except Exception as e:
        job["status"], job["error"] = "error", str(e)


@app.post("/api/generate")
def generate(req: Req, bg: BackgroundTasks, x_access_code: str | None = Header(None)):
    if ACCESS_CODE and x_access_code != ACCESS_CODE:
        raise HTTPException(401, "Access code မှားနေပါတယ်")
    if not req.topic.strip():
        raise HTTPException(400, "Topic is empty")
    job_id = uuid.uuid4().hex[:10]
    JOBS[job_id] = {"status": "queued"}
    bg.add_task(run_job, job_id, req)
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404)
    return JOBS[job_id]


@app.get("/api/video/{job_id}")
def video(job_id: str):
    f = OUT / job_id / "final.mp4"
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type="video/mp4", filename=f"video-{job_id}.mp4")


@app.get("/")
def index():
    return FileResponse("index.html")
