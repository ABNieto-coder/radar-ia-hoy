import csv
import glob
import json
import os
import random
import re
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import requests
from faster_whisper import WhisperModel
from PIL import Image, ImageDraw, ImageFont

from ig_publisher import publicar_reel_instagram

os.makedirs("work", exist_ok=True)
os.makedirs("output", exist_ok=True)
os.makedirs("clips_base", exist_ok=True)

RSS_FEEDS = [
    "https://news.mit.edu/topic/mitartificial-intelligence2-rss.xml",
    "https://www.sciencedaily.com/rss/computers_math/artificial_intelligence.xml",
    "https://techcrunch.com/category/artificial-intelligence/feed/",
]

DEFAULT_CLIPS = [
    "https://lightricks-ltx-video-distilled.hf.space/gradio_api/file=/tmp/gradio/43d3420825b4f3723fa6781726af6b5fb7756b6c00b1e1998f1db4133e0be175/output_91243.mp4",
    "https://lightricks-ltx-video-distilled.hf.space/gradio_api/file=/tmp/gradio/cdb036e778902e83aee65dc924a05dbcff5116e06c09089e9ae0a876b85b18ba/output_76602.mp4",
]

FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
VOZ_TTS = os.getenv("VOZ_TTS_ES_MX", "es-MX-DaliaNeural").strip()
VOICE_RATE = os.getenv("INPUT_VOICE_RATE", "+8%").strip()
PUBLICAR_IG = os.getenv("INPUT_PUBLICAR_IG", "false").strip().lower() == "true"

LOG_PATH = "ia_hoy_log.csv"


def cargar_urls_publicadas() -> set:
    if not os.path.exists(LOG_PATH):
        return set()
    urls = set()
    with open(LOG_PATH, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("source_url"):
                urls.add(row["source_url"].strip())
    return urls


def obtener_noticia_rss() -> dict:
    usadas = cargar_urls_publicadas()
    for feed_url in RSS_FEEDS:
        try:
            r = requests.get(feed_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
            if not r.ok:
                continue
            root = ET.fromstring(r.text)
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                desc = re.sub(r"<[^>]+>", " ", (item.findtext("description") or "")).strip()
                pub = (item.findtext("pubDate") or "").strip()
                if title and link and link not in usadas:
                    return {"title": title, "link": link, "description": desc[:800], "pubDate": pub}
        except Exception as e:
            print(f"[RSS] Aviso leyendo {feed_url}: {type(e).__name__}")
    return {}


def generar_guion_gemini(noticia: dict) -> dict:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("Falta GEMINI_API_KEY para generar el guion automatico (o pasa INPUT_SCRIPT manualmente).")

    prompt = f"""Eres guionista de Reels virales de noticias de IA (~22 segundos, estilo Morfeo Labs).
Usa EXCLUSIVAMENTE esta noticia verificada:
Titulo: {noticia.get('title')}
Resumen: {noticia.get('description')}
Fecha: {noticia.get('pubDate')}
Fuente URL: {noticia.get('link')}

Reglas del guion hablado (55 a 65 palabras, espanol mexicano neutro):
1. Gancho (0-4s): pregunta personal y alarmante dirigida a la persona afectada (ej. tu hijo, tu trabajo, tu salud, tu dinero), nunca empezando por la empresa.
2. Que paso en una frase clara.
3. Prueba con una cifra clave concreta del texto.
4. Resultado o fallo concreto.
5. Consecuencia real.
6. Cierre con pregunta binaria comentable (¿X o Y?).

Devuelve SOLO JSON valido con estas claves exactas:
{{
  "guion": "texto hablado completo de 55-65 palabras",
  "hook_top": "2-4 PALABRAS EN MAYUSCULAS (puede llevar \\n para 2 lineas)",
  "big_cifra": "CIFRA CLAVE EN MAYUSCULAS (puede llevar \\n)",
  "consecuencia_top": "2-4 PALABRAS EN MAYUSCULAS",
  "cierre_top": "¿OPCION A O B? EN MAYUSCULAS",
  "caption": "Primera linea el gancho, resumen breve con cifra, Fuente: [nombre y fecha], Comenta PALABRA_A o PALABRA_B, y 4 hashtags."
}}"""

    for model in ["gemini-2.5-flash", "gemini-2.0-flash"]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        res = requests.post(
            url,
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.6},
            },
            timeout=45,
        )
        if res.ok:
            data = res.json()
            txt = data["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(txt)
    raise RuntimeError("No se pudo generar el guion con Gemini API.")


def fmt_ts(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def ffprobe_dur(path: str) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path],
        text=True,
    ).strip()
    return float(out)


def preparar_clips(total_dur: float) -> str:
    urls_raw = os.getenv("INPUT_CLIP_URLS", "").strip()
    local_clips = sorted(glob.glob("clips_base/*.mp4"))
    fuentes = []

    if urls_raw:
        for idx, u in enumerate([x.strip() for x in urls_raw.split(",") if x.strip()]):
            p = f"work/dl_{idx}.mp4"
            r = requests.get(u, timeout=180)
            r.raise_for_status()
            with open(p, "wb") as f:
                f.write(r.content)
            fuentes.append(p)
    elif local_clips:
        random.shuffle(local_clips)
        fuentes = local_clips[:3]
    else:
        for idx, u in enumerate(DEFAULT_CLIPS):
            p = f"work/def_{idx}.mp4"
            r = requests.get(u, timeout=180)
            r.raise_for_status()
            with open(p, "wb") as f:
                f.write(r.content)
            fuentes.append(p)

    norm_paths = []
    acum = 0.0
    i = 0
    while acum < total_dur:
        src = fuentes[i % len(fuentes)]
        norm = f"work/norm_{i}.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-i", src,
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,format=yuv420p",
            "-an", "-c:v", "libx264", "-preset", "fast", "-crf", "18", norm
        ], check=True)
        norm_paths.append(norm)
        acum += ffprobe_dur(norm)
        i += 1

    with open("work/concat.txt", "w", encoding="utf-8") as f:
        for c in norm_paths:
            f.write(f"file '{os.path.abspath(c)}'\n")

    base_mp4 = "work/base_video.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "work/concat.txt",
        "-t", f"{total_dur:.3f}", "-c:v", "libx264", "-preset", "fast", "-crf", "18", base_mp4
    ], check=True)
    return base_mp4


def construir_ass(words: list, meta: dict, dur: float) -> str:
    ass_lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Hook,DejaVu Sans,92,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,6,2,8,40,40,90,1",
        "Style: Big,DejaVu Sans,110,&H0000E5FF,&H0000E5FF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,7,2,8,40,40,260,1",
        "Style: Sub,DejaVu Sans,54,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,4,1,2,60,60,150,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    hook_top = meta.get("hook_top", "").replace("\n", "\\N")
    big_cifra = meta.get("big_cifra", "").replace("\n", "\\N")
    cons_top = meta.get("consecuencia_top", "").replace("\n", "\\N")
    cierre_top = meta.get("cierre_top", "").replace("\n", "\\N")

    if hook_top:
        ass_lines.append(f"Dialogue: 1,0:00:00.00,{fmt_ts(dur * 0.22)},Hook,,0,0,0,,{hook_top}")
    if big_cifra:
        ass_lines.append(f"Dialogue: 1,{fmt_ts(dur * 0.28)},{fmt_ts(dur * 0.62)},Big,,0,0,0,,{big_cifra}")
    if cons_top:
        ass_lines.append(f"Dialogue: 1,{fmt_ts(dur * 0.65)},{fmt_ts(dur * 0.84)},Hook,,0,0,0,,{cons_top}")
    if cierre_top:
        ass_lines.append(f"Dialogue: 1,{fmt_ts(dur * 0.85)},{fmt_ts(dur)},Hook,,0,0,0,,{cierre_top}")

    for i in range(0, len(words), 6):
        chunk = words[i:i+6]
        s = chunk[0][0] + 0.3
        e = min(dur, chunk[-1][1] + 0.3)
        txt = " ".join(w[2] for w in chunk)
        ass_lines.append(f"Dialogue: 0,{fmt_ts(s)},{fmt_ts(e)},Sub,,0,0,0,,{txt}")

    ass_path = "work/subs.ass"
    with open(ass_path, "w", encoding="utf-8") as f:
        f.write("\n".join(ass_lines))
    return ass_path


def generar_portada(video_path: str, hook_top: str, big_cifra: str) -> str:
    raw_jpg = "work/frame_portada.jpg"
    out_jpg = "output/portada.jpg"
    subprocess.run(["ffmpeg", "-y", "-ss", "2.0", "-i", video_path, "-frames:v", "1", raw_jpg], check=True)
    img = Image.open(raw_jpg).convert("RGB")
    draw = ImageDraw.Draw(img)
    f_hook = ImageFont.truetype(FONT_BOLD, 82)
    f_big = ImageFont.truetype(FONT_BOLD, 96)

    def draw_centered(txt, y, font, fill):
        for line in txt.replace("\\N", "\n").split("\n"):
            bbox = draw.textbbox((0, 0), line, font=font)
            tw = bbox[2] - bbox[0]
            x = (1080 - tw) // 2
            draw.text((x, y), line, font=font, fill=fill, stroke_width=6, stroke_fill=(0, 0, 0))
            y += (bbox[3] - bbox[1]) + 14
        return y

    y_next = draw_centered(hook_top.replace("\n", "\n"), 120, f_hook, (255, 255, 255))
    if big_cifra:
        draw_centered(big_cifra.replace("\n", "\n"), y_next + 16, f_big, (255, 229, 0))

    img.save(out_jpg, quality=92)
    return out_jpg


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
        print(f"[TG] Error: {type(e).__name__}")


def main():
    manual_script = os.getenv("INPUT_SCRIPT", "").strip()
    manual_hook = os.getenv("INPUT_HEADLINE", "").strip()
    noticia = {}

    if manual_script:
        meta = {
            "guion": manual_script,
            "hook_top": manual_hook or "IA HOY",
            "big_cifra": os.getenv("INPUT_BIG_CIFRA", "").strip(),
            "consecuencia_top": os.getenv("INPUT_CONSECUENCIA", "").strip(),
            "cierre_top": os.getenv("INPUT_CIERRE", "").strip(),
            "caption": os.getenv("INPUT_CAPTION", "").strip() or f"{manual_hook}\n\n#InteligenciaArtificial #IA #NoticiasIA",
        }
    else:
        noticia = obtener_noticia_rss()
        if not noticia:
            raise RuntimeError("No se encontraron noticias nuevas en los feeds RSS.")
        meta = generar_guion_gemini(noticia)

    voz_mp3 = "work/voz.mp3"
    subprocess.run([
        "edge-tts", "--voice", VOZ_TTS, f"--rate={VOICE_RATE}",
        "--text", meta["guion"], "--write-media", voz_mp3
    ], check=True)

    voz_dur = ffprobe_dur(voz_mp3)
    total_dur = max(18.0, min(26.0, voz_dur + 1.3))

    model = WhisperModel("small", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(voz_mp3, language="es", word_timestamps=True)
    words = []
    for seg in segments:
        if seg.words:
            for w in seg.words:
                words.append((w.start, w.end, w.word.strip()))

    base_mp4 = preparar_clips(total_dur)
    ass_path = construir_ass(words, meta, total_dur)

    final_mp4 = "output/final_reel_ia_hoy.mp4"
    musica_files = sorted(glob.glob("clips_base/musica.*"))
    if musica_files:
        fc = (
            f"[1:a]adelay=300|300,apad[v];"
            f"[2:a]volume=0.12,afade=t=out:st={max(1.0, total_dur - 1.5):.2f}:d=1.5[m];"
            f"[v][m]amix=inputs=2:duration=first[aout]"
        )
        cmd = [
            "ffmpeg", "-y", "-i", base_mp4, "-i", voz_mp3, "-stream_loop", "-1", "-i", musica_files[0],
            "-filter_complex", fc, "-vf", f"ass={ass_path}",
            "-map", "0:v", "-map", "[aout]", "-t", f"{total_dur:.3f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "24000", "-ac", "1", "-b:a", "102k", final_mp4
        ]
    else:
        cmd = [
            "ffmpeg", "-y", "-i", base_mp4, "-i", voz_mp3,
            "-vf", f"ass={ass_path}",
            "-af", "adelay=300|300,apad",
            "-map", "0:v", "-map", "1:a", "-t", f"{total_dur:.3f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "24000", "-ac", "1", "-b:a", "102k", final_mp4
        ]
    subprocess.run(cmd, check=True)

    generar_portada(base_mp4, meta.get("hook_top", ""), meta.get("big_cifra", ""))
    with open("output/caption.txt", "w", encoding="utf-8") as f:
        f.write(meta["caption"])

    media_id = ""
    if PUBLICAR_IG:
        media_id = publicar_reel_instagram(final_mp4, meta["caption"])

    existe = os.path.exists(LOG_PATH)
    with open(LOG_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if not existe:
            w.writerow(["fecha_utc", "hook_top", "source_url", "media_id"])
        w.writerow([datetime.now(timezone.utc).isoformat(), meta.get("hook_top", ""), noticia.get("link", "manual"), media_id])

    notificar_telegram(final_mp4, f"Reel IA HOY ({total_dur:.1f}s): {meta.get('hook_top')}\n{meta['caption'][:500]}")


if __name__ == "__main__":
    main()
