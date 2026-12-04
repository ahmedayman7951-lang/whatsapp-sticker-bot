
import os
import tempfile
import subprocess
import requests
import imageio_ffmpeg

from flask import Flask, request, jsonify

app = Flask(__name__)

# WhatsApp settings
ACCESS_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
PHONE_NUMBER_ID = os.getenv("PHONE_NUMBER_ID", "")
VERIFY_TOKEN = os.getenv("VERIFY_TOKEN", "")
APP_SECRET = os.getenv("META_APP_SECRET", "")

GRAPH_VERSION = os.getenv("GRAPH_API_VERSION", "v23.0")
BASE_URL = f"https://graph.facebook.com/{GRAPH_VERSION}"

# FFmpeg executable bundled with imageio-ffmpeg
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def headers():
    return {"Authorization": f"Bearer {ACCESS_TOKEN}"}


def send_text(to, message):
    url = f"{BASE_URL}/{PHONE_NUMBER_ID}/messages"

    response = requests.post(
        url,
        headers=headers(),
        json={
            "messaging_product": "whatsapp",
            "to": to,
            "type": "text",
            "text": {"body": message}
        },
        timeout=30
    )
    response.raise_for_status()


def download_video(media_id, output_path):
    response = requests.get(
        f"{BASE_URL}/{media_id}",
        headers=headers(),
        timeout=30
    )
    response.raise_for_status()

    media_url = response.json()["url"]

    video = requests.get(
        media_url,
        headers=headers(),
        timeout=90
    )
    video.raise_for_status()

    if len(video.content) > 16 * 1024 * 1024:
        raise ValueError("الفيديو أكبر من الحد المسموح به.")

    with open(output_path, "wb") as f:
        f.write(video.content)


def convert_to_sticker(video_path, sticker_path):
    settings = [
        (12, 65),
        (10, 55),
        (8, 45),
        (7, 35)
    ]

    for fps, quality in settings:
        command = [
            FFMPEG, "-y",
            "-i", video_path,
            "-t", "10",
            "-vf",
            f"fps={fps},scale=512:512:force_original_aspect_ratio=increase,crop=512:512",
            "-an",
            "-loop", "0",
            "-c:v", "libwebp",
            "-lossless", "0",
            "-q:v", str(quality),
            "-compression_level", "6",
            "-preset", "default",
            "-f", "webp",
            sticker_path
        ]

        subprocess.run(
            command,
            check=True,
            capture_output=True,
            timeout=120
        )

        if os.path.getsize(sticker_path) <= 500 * 1024:
            return

    raise ValueError("حجم الستيكر كبير. جرب فيديو أقصر.")


def send_sticker(to, sticker_path):
    url = f"{BASE_URL}/{PHONE_NUMBER_ID}/media"

    with open(sticker_path, "rb") as sticker_file:
        upload = requests.post(
            url,
            headers=headers(),
            data={
                "messaging_product": "whatsapp"
            },
            files={
                "file": (
                    "sticker.webp",
                    sticker_file,
                    "image/webp"
                )
            },
            timeout=90
        )

    upload.raise_for_status()
    media_id = upload.json()["id"]

    result = requests.post(
        f"{BASE_URL}/{PHONE_NUMBER_ID}/messages",
        headers=headers(),
        json={
            "messaging_product": "whatsapp",
            "to": to,
            "type": "sticker",
            "sticker": {"id": media_id}
        },
        timeout=30
    )

    result.raise_for_status()


def process_video(sender, media_id):
    with tempfile.TemporaryDirectory() as folder:
        video_path = os.path.join(folder, "video.mp4")
        sticker_path = os.path.join(folder, "sticker.webp")

        download_video(media_id, video_path)
        convert_to_sticker(video_path, sticker_path)
        send_sticker(sender, sticker_path)


@app.route("/", methods=["GET"])
def home():
    return "WhatsApp Sticker Bot is running!", 200


@app.route("/webhook", methods=["GET"])
def verify_webhook():
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")

    if mode == "subscribe" and token == VERIFY_TOKEN:
        return challenge, 200

    return "Verification failed", 403


@app.route("/webhook", methods=["POST"])
def receive_message():
    data = request.get_json(silent=True) or {}

    if data.get("object") != "whatsapp_business_account":
        return jsonify({"status": "ignored"}), 200

    try:
        for entry in data.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})

                for message in value.get("messages", []):
                    sender = message.get("from")

                    if not sender:
                        continue

                    if message.get("type") != "video":
                        send_text(
                            sender,
                            "ابعتلي فيديو عشان أحوله لستيكر متحرك 🎬"
                        )
                        continue

                    media_id = message.get("video", {}).get("id")

                    if media_id:
                        try:
                            process_video(sender, media_id)
                        except Exception as error:
                            print("Video processing error:", str(error))
                            send_text(
                                sender,
                                "حصلت مشكلة في تحويل الفيديو. "
                                "جرب فيديو أقصر أو بجودة أقل."
                            )

    except Exception as error:
        print("Webhook error:", str(error))

    return jsonify({"status": "ok"}), 200


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", 5000))
    )
