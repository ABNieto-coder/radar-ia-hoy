import os
import time
import requests

IG_API_VERSION = "v27.0"


def publicar_reel_instagram(ruta_mp4: str, caption: str) -> str:
    ig_user_id = os.getenv("IG_USER_ID", "").strip()
    access_token = os.getenv("IG_ACCESS_TOKEN", "").strip()

    if not ig_user_id or not access_token:
        print("[IG] IG_USER_ID o IG_ACCESS_TOKEN no configurados; se omite publicacion.")
        return ""

    if not os.path.exists(ruta_mp4) or os.path.getsize(ruta_mp4) == 0:
        print("[IG] Archivo MP4 vacio o inexistente.")
        return ""

    file_size = os.path.getsize(ruta_mp4)
    payload_init = {
        "media_type": "REELS",
        "upload_type": "resumable",
        "caption": caption,
        "share_to_feed": "true",
        "access_token": access_token,
    }

    res_init = requests.post(
        f"https://graph.facebook.com/{IG_API_VERSION}/{ig_user_id}/media",
        data=payload_init,
        timeout=30,
    )
    data_init = res_init.json()
    if "id" not in data_init:
        err = data_init.get("error", {}) if isinstance(data_init, dict) else {}
        print(f"[IG] Error iniciando contenedor: code={err.get('code')} msg={err.get('message', '')}")
        return ""

    creation_id = data_init["id"]
    upload_uri = data_init.get(
        "uri",
        f"https://rupload.facebook.com/ig-api-upload/{IG_API_VERSION}/{creation_id}",
    )

    with open(ruta_mp4, "rb") as f_video:
        res_up = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {access_token}",
                "Content-Type": "video/mp4",
                "offset": "0",
                "file_size": str(file_size),
            },
            data=f_video,
            timeout=120,
        )

    try:
        data_up = res_up.json()
    except Exception:
        data_up = {}

    if not res_up.ok or data_up.get("success") is False:
        print(f"[IG] Error subiendo video (HTTP {res_up.status_code})")
        return ""

    for _ in range(24):
        time.sleep(5)
        try:
            res_st = requests.get(
                f"https://graph.facebook.com/{IG_API_VERSION}/{creation_id}",
                params={"fields": "status_code,status", "access_token": access_token},
                timeout=20,
            )
            status_data = res_st.json()
        except Exception as e:
            print(f"[IG] Aviso consultando estado: {type(e).__name__}")
            continue

        status_code = status_data.get("status_code")
        if status_code == "FINISHED":
            break
        if status_code in ("ERROR", "EXPIRED"):
            print(f"[IG] Meta rechazo el video: {status_code}")
            return ""
    else:
        print("[IG] Tiempo agotado esperando procesamiento de Meta.")
        return ""

    res_pub = requests.post(
        f"https://graph.facebook.com/{IG_API_VERSION}/{ig_user_id}/media_publish",
        data={
            "creation_id": creation_id,
            "access_token": access_token,
        },
        timeout=30,
    )
    data_pub = res_pub.json()
    if "id" not in data_pub:
        err = data_pub.get("error", {}) if isinstance(data_pub, dict) else {}
        print(f"[IG] Error publicando: code={err.get('code')} msg={err.get('message', '')}")
        return ""

    media_id = str(data_pub["id"])
    print(f"[IG] Reel publicado con exito. ID: {media_id}")
    return media_id
