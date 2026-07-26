import cv2
import numpy as np
import time
import base64
import threading
import requests
import json
import os
from cvzone.HandTrackingModule import HandDetector
from cvzone.PoseModule import PoseDetector
from pose_estimation import draw_pose_skeleton, draw_hand_skeleton
from voice_output import speak, label_to_speech

# ─────────────────────────────────────────────────────────
# CONFIG
# ─────────────────────────────────────────────────────────
API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    f"gemini-2.5-flash:generateContent?key={API_KEY}"
)

ETHSL_PROMPT = (
    "You are an expert in Ethiopian Sign Language (EthSL). "
    "You are analyzing a webcam frame of a person performing a sign. "
    "Your task is to identify what sign the person is making and translate it into its spoken Ethiopian/English equivalent. "
    "Focus on the hand shape, hand position relative to the body, and any visible movement indicators. "
    "Be concise and direct. "
    "Respond in this exact JSON format: "
    "{\"sign\": \"YES\", \"confidence\": \"92%\", \"description\": \"Head nodding or open hand moving downward\"} "
    "Replace YES with the actual sign you identify. "
    "If you cannot identify a clear sign, respond: "
    "{\"sign\": \"UNKNOWN\", \"confidence\": \"0%\", \"description\": \"No recognizable sign detected\"} "
    "Return only the valid JSON object, nothing else."
)

# ─────────────────────────────────────────────────────────
# SHARED STATE (written by thread, read by main loop)
# ─────────────────────────────────────────────────────────
gemini_result = {"sign": "Waiting...", "confidence": "", "description": "Press SPACE to query Gemini"}
is_processing = False
voice_enabled = True
transcript = []


def query_gemini_async(image_bytes):
    """Encodes image to base64, POSTs to Gemini, parses JSON response."""
    global gemini_result, is_processing, transcript
    is_processing = True

    try:
        if not API_KEY:
            gemini_result = {
                "sign": "Error",
                "confidence": "",
                "description": "Set GEMINI_API_KEY environment variable",
            }
            return

        base64_image = base64.b64encode(image_bytes).decode('utf-8')

        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": "image/jpeg",
                                "data": base64_image
                            }
                        },
                        {
                            "text": ETHSL_PROMPT
                        }
                    ]
                }
            ]
        }

        print("\n📸 Sending frame to Gemini...")
        response = requests.post(URL, json=payload, timeout=20)

        print(f"[HTTP STATUS]: {response.status_code}")
        print(f"[HTTP HEADERS]: Content-Type={response.headers.get('Content-Type', 'N/A')}")

        if response.status_code != 200:
            print(f"[HTTP ERROR BODY]:\n{response.text}\n")
            gemini_result = {"sign": "API Error", "confidence": "", "description": f"HTTP {response.status_code}"}
            return

        response.raise_for_status()
        data = response.json()

        # Extract response text
        description_text = data['candidates'][0]['content']['parts'][0]['text'].strip()
        print(f"\n[Gemini Raw Response]:\n{description_text}")
        print("-" * 40)

        # Strip markdown code block if model wraps it
        if description_text.startswith("```"):
            description_text = description_text.split("```")[1]
            if description_text.startswith("json"):
                description_text = description_text[4:]

        parsed = json.loads(description_text.strip())
        gemini_result = {
            "sign": parsed.get("sign", "UNKNOWN"),
            "confidence": parsed.get("confidence", ""),
            "description": parsed.get("description", "")
        }
        spoken = label_to_speech(gemini_result["sign"])
        if spoken and voice_enabled:
            speak(spoken)
            if not transcript or transcript[-1] != spoken:
                transcript.append(spoken)
            print(f"[TEXT+VOICE] {spoken}")

    except (KeyError, IndexError, json.JSONDecodeError) as e:
        print(f"[PARSE ERROR]: {e}")
        gemini_result = {"sign": "Parse Error", "confidence": "", "description": str(e)}
    except Exception as e:
        print(f"[REQUEST ERROR]: {e}")
        gemini_result = {"sign": "Error", "confidence": "", "description": str(e)[:60]}
    finally:
        is_processing = False
        print(f"[Done] Prediction: {gemini_result['sign']} ({gemini_result['confidence']})\n")


# ─────────────────────────────────────────────────────────
# MAIN LOOP
# ─────────────────────────────────────────────────────────
def main():
    global gemini_result, is_processing, voice_enabled

    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("Error: Could not open webcam.")
        return

    pose_detector = PoseDetector(
        staticMode=False,
        modelComplexity=1,
        smoothLandmarks=True,
        detectionCon=0.5,
        trackCon=0.5,
        inferWidth=480,
        skipFrames=1,
        useThread=True
    )

    hand_detector = HandDetector(
        staticMode=False,
        maxHands=2,
        modelComplexity=1,
        detectionCon=0.5,
        minTrackCon=0.5
    )

    print("\n" + "=" * 60)
    print("           EZN - GEMINI EthSL DETECTOR")
    print("=" * 60)
    print("  [SPACE]  Snap frame → text + voice")
    print("  [V]      Toggle voice")
    print("  [Q/ESC]  Quit")
    if not API_KEY:
        print("  WARNING: Set GEMINI_API_KEY before using SPACE.")
    print("=" * 60 + "\n")

    prev_time = time.time()

    while True:
        ret, frame = cap.read()
        if not ret:
            time.sleep(0.05)
            continue

        frame = cv2.flip(frame, 1)
        h, w, _ = frame.shape
        black_frame = np.zeros_like(frame)

        # Track pose and hands
        pose_out = pose_detector.findPose(frame, draw=False)
        frame = pose_out[0] if isinstance(pose_out, tuple) else pose_out
        pose_lmList, _ = pose_detector.findPosition(frame, draw=False)
        hands, frame = hand_detector.findHands(frame, draw=False, flipType=False)

        # Capture the clean frame BEFORE drawing skeleton overlays
        raw_frame = frame.copy()

        # Draw skeleton on both display feeds
        if pose_lmList:
            draw_pose_skeleton(frame, pose_lmList, color_line=(0, 255, 255), color_node=(0, 255, 0))
            draw_pose_skeleton(black_frame, pose_lmList, color_line=(0, 255, 255), color_node=(0, 255, 0))
        if hands:
            for i, hand in enumerate(hands):
                c = (255, 0, 255) if i == 0 else (255, 128, 0)
                draw_hand_skeleton(frame, hand["lmList"], color_line=c, color_node=(0, 255, 255))
                draw_hand_skeleton(black_frame, hand["lmList"], color_line=c, color_node=(0, 255, 255))

        # Keyboard input
        key = cv2.waitKey(1) & 0xFF

        # SPACE → trigger Gemini with clean raw image
        if key == ord(' ') and not is_processing:
            gemini_result = {"sign": "Thinking...", "confidence": "", "description": "Calling Gemini API..."}
            _, encoded_img = cv2.imencode('.jpg', raw_frame)
            img_bytes = encoded_img.tobytes()
            thread = threading.Thread(target=query_gemini_async, args=(img_bytes,))
            thread.daemon = True
            thread.start()
        elif key == ord('v'):
            voice_enabled = not voice_enabled
            print(f"Voice {'enabled' if voice_enabled else 'muted'}.")

        # FPS
        curr_time = time.time()
        fps = 1.0 / max(curr_time - prev_time, 1e-6)
        prev_time = curr_time

        # ── Draw UI overlay ──
        sign = gemini_result["sign"]
        confidence = gemini_result["confidence"]
        desc = gemini_result["description"]
        display_sign = label_to_speech(sign) or sign

        sign_color = (0, 255, 100) if sign == "YES" else (0, 80, 255) if sign == "NO" else (200, 200, 200)

        # Large sign badge
        (bw, bh), _ = cv2.getTextSize(display_sign, cv2.FONT_HERSHEY_DUPLEX, 2.2, 4)
        bx = (w - bw) // 2
        by = 85
        overlay = frame.copy()
        cv2.rectangle(overlay, (bx - 20, by - bh - 12), (bx + bw + 20, by + 12), (15, 15, 15), -1)
        cv2.addWeighted(overlay, 0.6, frame, 0.4, 0, frame)
        cv2.putText(frame, display_sign, (bx, by), cv2.FONT_HERSHEY_DUPLEX, 2.2, sign_color, 4)

        # Confidence & description bar
        voice_tag = "VOICE ON" if voice_enabled else "VOICE OFF"
        cv2.putText(frame, f"{confidence}  {desc[:55]}", (15, h - 50), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (200, 200, 200), 1)
        cv2.putText(frame, f"[SPACE] Text+Voice  |  [V] {voice_tag}  |  [Q] Quit", (15, h - 22), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (120, 120, 120), 1)
        cv2.putText(frame, f"FPS: {int(fps)}", (w - 115, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 0), 2)
        if transcript:
            cv2.putText(frame, "Text: " + " ".join(transcript[-8:]), (15, h - 72), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (220, 220, 220), 1)

        # Orange pulsing dot when processing
        if is_processing:
            cv2.circle(frame, (w - 25, 25), 10, (0, 140, 255), -1)
            cv2.putText(frame, "...", (w - 55, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 140, 255), 2)

        cv2.imshow("EZN - Live Feed (Gemini)", frame)
        cv2.imshow("EZN - Skeleton (Gemini)", black_frame)

        if key in [ord('q'), 27]:
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
