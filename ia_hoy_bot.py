import csv
import os
import subprocess
from datetime import datetime, timezone
import requests
from faster_whisper import WhisperModel
from ig_publisher import publicar_reel_instagram

os.makedirs("work", exist_ok=True)
os.makedirs("output", exist_ok=True)

HEADLINE = os.getenv("INPUT_HEADLINE", "¿IA QUE LEE TU RESPIRACIÓN?").strip()
DATE_LABEL = os.getenv("INPUT_DATE_LABEL", "IA HOY").strip()
SCRIPT = os.getenv("INPUT_SCRIPT", "").strip()
CLIP_URLS = [u.strip() for u in os.getenv("INPUT_CLIP_URLS", "").split(",") if u.strip()]
VOICE_RATE = os.getenv("INPUT_VOICE_RATE", "+15%").strip()
CAPTION = os.getenv("INPUT_CAPTION", "").strip()
PUBLICAR_IG = os.getenv("INPUT_PUBLICAR_IG", "false").strip().lower() == "true"

if not SCRIPT or not CLIP_URLS:
    raise ValueError("Se requieren INPUT_SCRIPT e INPUT_CLIP_URLS.")


def fmt_ts(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def notificar_telegram(ruta_mp4: str, texto: str):
    token = os.getenv("TELEGRAM_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_ADMIN_CHAT_ID", "").strip()
    if not token or not chat_id:
        return
    try:
        with open(ruta_mp4, "rb") as f:
            requests.post(
                f"https://api.telegram.org/bot{token}/sendVideo",
                data={"chat_id": chat_id, "caption": texto[:1000]},
                files={"video": f},
                timeout=120,
            )
    except Exception as e:
        print(f"[TG] Error enviando video: {type(e).__name__}")


def main():
    clip_files = []
    for idx, url in enumerate(CLIP_URLS):
        raw_path = f"work/clip_{idx}.mp4"
        r = requests.get(url, timeout=180)
        r.raise_for_status()
        with open(raw_path, "wb") as f:
            f.write(r.content)

        norm_path = f"work/norm_{idx}.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-i", raw_path,
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p",
            "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18", norm_path
        ], check=True)
        clip_files.append(norm_path)

    with open("work/concat.txt", "w", encoding="utf-8") as f:
        for c in clip_files:
            f.write(f"file '{os.path.abspath(c)}'\n")

    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "work/concat.txt",
        "-c", "copy", "work/base_video.mp4"
    ], check=True)

    audio_mp3 = "work/voice.mp3"
    subprocess.run([
        "edge-tts", "--voice", "es-MX-JorgeNeural",
        f"--rate={VOICE_RATE}", "--text", SCRIPT, "--write-media", audio_mp3
    ], check=True)

    model = WhisperModel("small", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(audio_mp3, language="es", word_timestamps=True)
    words = []
    for seg in segments:
        if seg.words:
            for w in seg.words:
                words.append((w.start, w.end, w.word.strip()))

    ass_lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Karaoke,DejaVu Sans,64,&H0000D6FF,&H00FFFFFF,&H00000000,&H99000000,-1,0,0,0,100,100,0,0,1,4,0,2,60,60,260,1",
        "Style: Pill,DejaVu Sans,32,&H00FFFFFF,&H00FFFFFF,&H00000000,&HB0000000,-1,0,0,0,100,100,0,0,3,14,0,8,40,40,90,1",
        "Style: Banner,DejaVu Sans,46,&H0014100A,&H0014100A,&H0000D6FF,&H0000D6FF,-1,0,0,0,100,100,0,0,3,18,0,8,40,40,175,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        f"Dialogue: 1,0:00:00.00,0:05:00.00,Pill,,0,0,0,,{DATE_LABEL}",
        f"Dialogue: 1,0:00:00.00,0:05:00.00,Banner,,0,0,0,,{HEADLINE}",
    ]

    for i in range(0, len(words), 3):
        chunk = words[i:i+3]
        c_start = chunk[0][0]
        c_end = chunk[-1][1]
        k_text = ""
        for w_s, w_e, w_txt in chunk:
            cs = max(5, int(round((w_e - w_s) * 100)))
            k_text += f"{{\\kf{cs}}}{w_txt} "
        ass_lines.append(f"Dialogue: 0,{fmt_ts(c_start)},{fmt_ts(c_end)},Karaoke,,0,0,0,,{k_text.strip()}")

    with open("work/subs.ass", "w", encoding="utf-8") as f:
        f.write("\n".join(ass_lines))

    final_mp4 = "output/final_tiktok_ia_hoy.mp4"
    subprocess.run([
        "ffmpeg", "-y",
        "-i", "work/base_video.mp4",
        "-i", audio_mp3,
        "-vf", "ass=work/subs.ass",
        "-map", "0:v", "-map", "1:a",
        "-shortest",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        final_mp4
    ], check=True)

    media_id = ""
    if PUBLICAR_IG:
        final_caption = CAPTION or f"{HEADLINE}\n\n#InteligenciaArtificial #IA #Tecnologia #RadarDeDescuentosMX"
        media_id = publicar_reel_instagram(final_mp4, final_caption)

    log_path = "ia_hoy_log.csv"
    existe = os.path.exists(log_path)
    with open(log_path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if not existe:
            w.writerow(["fecha_utc", "headline", "media_id"])
        w.writerow([datetime.now(timezone.utc).isoformat(), HEADLINE, media_id])

    notificar_telegram(final_mp4, f"Video IA HOY listo: {HEADLINE} (IG ID: {media_id or 'solo archivo'})")


if __name__ == "__main__":
    main()
