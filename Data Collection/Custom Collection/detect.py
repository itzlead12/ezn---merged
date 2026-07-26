import cv2
import numpy as np
import csv
import os
import time
import pickle
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split
from sklearn.metrics import classification_report, accuracy_score
from cvzone.HandTrackingModule import HandDetector
from cvzone.PoseModule import PoseDetector
from pose_estimation import draw_pose_skeleton, draw_hand_skeleton, extract_features
from voice_output import speak, label_to_speech

CSV_FILE = "dataset.csv"
MODEL_FILE = "rf_model.pkl"

# Spoken / displayed phrases for known labels
SIGN_TEXT = {
    "YES": "Yes",
    "NO": "No",
}

# ─────────────────────────────────────────────────────────
# DATA LOADING
# ─────────────────────────────────────────────────────────

def normalize_vector(features):
    """
    Normalizes a 225-element raw coordinate vector.
    - Set origin (0,0,0) to the mid-shoulder point (average of Left Shoulder (11) and Right Shoulder (12)).
    - Scales coordinates by dividing by the distance between Left Shoulder and Right Shoulder.
    """
    if len(features) != 225:
        return features

    # Pose landmarks: 33 items of (x,y,z) starting at index 0.
    # Left Shoulder = index 11 (values 33, 34, 35)
    # Right Shoulder = index 12 (values 36, 37, 38)
    
    # Extract left and right shoulder coordinates
    l_sh = np.array(features[33:36])
    r_sh = np.array(features[36:39])
    
    # Mid-shoulder as origin
    origin = (l_sh + r_sh) / 2.0
    
    # Distance between shoulders as scale factor
    scale = np.linalg.norm(l_sh - r_sh)
    if scale < 0.001:
        # Fallback to no scaling, use nose (0:3) as origin if shoulders are missing/collapsed
        nose = np.array(features[0:3])
        if np.linalg.norm(nose) > 0.001:
            origin = nose
        else:
            origin = np.array([0.0, 0.0, 0.0])
        scale = 1.0

    normalized = []
    # Loop over all 75 landmarks (33 pose + 21 hand1 + 21 hand2)
    for i in range(75):
        idx = i * 3
        pt = np.array(features[idx:idx+3])
        # If the point is exactly zero (missing hand), keep it as zero
        if np.all(pt == 0.0):
            normalized.extend([0.0, 0.0, 0.0])
        else:
            norm_pt = (pt - origin) / scale
            normalized.extend(norm_pt.tolist())
            
    return normalized

def load_and_clean_dataset(csv_path):
    """Loads dataset.csv, skips malformed rows, normalizes coordinates, returns X, y arrays."""
    X, y = [], []
    skipped = 0

    with open(csv_path, mode='r') as f:
        reader = csv.reader(f)
        next(reader)  # skip header
        for row in reader:
            if not row:
                continue

            # Repair merged label+number cells (e.g. 'YES257')
            import re
            fixed = []
            for val in row:
                try:
                    float(val)
                    fixed.append(val)
                except ValueError:
                    match = re.match(r'^([A-Za-z_]+)([-\d].*)$', val)
                    if match:
                        fixed.append(match.group(2))   # numeric portion
                        fixed.append(match.group(1))   # label
                    else:
                        fixed.append(val)

            if len(fixed) != 226:
                skipped += 1
                continue

            try:
                raw_features = [float(v) for v in fixed[:225]]
                label = fixed[225].strip().upper()
                
                # Normalize features before training
                normalized_features = normalize_vector(raw_features)
                X.append(normalized_features)
                y.append(label)
            except (ValueError, IndexError):
                skipped += 1

    print(f"Loaded {len(X)} valid normalized samples. Skipped {skipped} malformed rows.")
    return np.array(X), np.array(y)


# ─────────────────────────────────────────────────────────
# TRAINING
# ─────────────────────────────────────────────────────────

def train_model(X, y):
    """Trains and evaluates a Random Forest classifier. Saves to disk."""
    print("\nTraining Random Forest model...")

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    clf = RandomForestClassifier(
        n_estimators=200,
        max_depth=None,
        random_state=42,
        n_jobs=-1
    )
    clf.fit(X_train, y_train)

    y_pred = clf.predict(X_test)
    acc = accuracy_score(y_test, y_pred)
    print(f"\nTest Accuracy: {acc * 100:.2f}%")
    print("\nClassification Report:")
    print(classification_report(y_test, y_pred))

    with open(MODEL_FILE, 'wb') as f:
        pickle.dump(clf, f)
    print(f"Model saved to '{MODEL_FILE}'")

    return clf


def load_or_train_model():
    """Loads saved model if it exists, otherwise trains a fresh one."""
    if os.path.exists(MODEL_FILE):
        print(f"Loading saved model from '{MODEL_FILE}'...")
        with open(MODEL_FILE, 'rb') as f:
            clf = pickle.load(f)
        print("Model loaded.")
        return clf

    if not os.path.exists(CSV_FILE):
        print(f"Error: '{CSV_FILE}' not found. Run collection.py first.")
        return None

    X, y = load_and_clean_dataset(CSV_FILE)
    if len(X) == 0:
        print("No usable data found. Exiting.")
        return None

    return train_model(X, y)


# ─────────────────────────────────────────────────────────
# REAL-TIME DETECTION LOOP
# ─────────────────────────────────────────────────────────

def run_detection(clf):
    """Opens webcam and runs real-time YES/NO sign detection."""

    cap = cv2.VideoCapture(0)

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

    # Smoothing: keep last N predictions and use majority vote
    SMOOTH_WINDOW = 10
    pred_buffer = []
    last_spoken = None
    last_spoken_at = 0.0
    SPEAK_COOLDOWN = 1.6  # seconds between identical voice announcements
    MIN_SPEAK_CONF = 0.55
    transcript = []

    # Label color map
    LABEL_COLORS = {
        "YES": (0, 255, 100),
        "NO":  (0, 80, 255),
    }

    print("\nDetection running. Press 'q' to quit.")
    print("Press 'r' to retrain model from scratch.")
    print("Press 'v' to toggle voice. Hand signs → text + speech.\n")

    voice_enabled = True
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

        # Draw skeletons
        if pose_lmList:
            draw_pose_skeleton(frame, pose_lmList, color_line=(0, 255, 255), color_node=(0, 255, 0))
            draw_pose_skeleton(black_frame, pose_lmList, color_line=(0, 255, 255), color_node=(0, 255, 0))
        if hands:
            for i, hand in enumerate(hands):
                c = (255, 0, 255) if i == 0 else (255, 128, 0)
                draw_hand_skeleton(frame, hand["lmList"], color_line=c, color_node=(0, 255, 255))
                draw_hand_skeleton(black_frame, hand["lmList"], color_line=c, color_node=(0, 255, 255))

        # Extract 225-element feature vector
        features = extract_features(pose_lmList, hands)

        # Only predict if we have some real data (not all zeros)
        prediction = "..."
        confidence = 0.0
        is_active = any(v != 0.0 for v in features[:99])  # pose detected

        if is_active and len(features) == 225:
            # Normalize live coordinates locally
            normalized_features = normalize_vector(features)
            proba = clf.predict_proba([normalized_features])[0]
            pred_idx = np.argmax(proba)
            raw_pred = clf.classes_[pred_idx]
            confidence = proba[pred_idx]

            # Buffer for smoothing
            pred_buffer.append(raw_pred)
            if len(pred_buffer) > SMOOTH_WINDOW:
                pred_buffer.pop(0)

            # Majority vote over the buffer
            from collections import Counter
            prediction = Counter(pred_buffer).most_common(1)[0][0]
        else:
            pred_buffer.clear()
            prediction = "No pose"
            confidence = 0.0

        spoken_text = SIGN_TEXT.get(prediction, label_to_speech(prediction))
        # Voice: speak when a stable, confident sign is held
        now = time.time()
        if (
            voice_enabled
            and spoken_text
            and confidence >= MIN_SPEAK_CONF
            and len(pred_buffer) >= SMOOTH_WINDOW
            and prediction == pred_buffer[-1]
            and (prediction != last_spoken or (now - last_spoken_at) >= SPEAK_COOLDOWN * 2)
        ):
            # Require buffer agreement
            from collections import Counter
            if Counter(pred_buffer).most_common(1)[0][1] >= max(6, SMOOTH_WINDOW // 2):
                if prediction != last_spoken or (now - last_spoken_at) >= SPEAK_COOLDOWN:
                    speak(spoken_text)
                    last_spoken = prediction
                    last_spoken_at = now
                    if not transcript or transcript[-1] != spoken_text:
                        transcript.append(spoken_text)
                        print(f"[TEXT+VOICE] {spoken_text} ({confidence*100:.0f}%)")

        # FPS calculation
        curr_time = time.time()
        fps = 1.0 / (curr_time - prev_time)
        prev_time = curr_time

        # ── Overlay: Live Camera Frame ──
        label_color = LABEL_COLORS.get(prediction, (200, 200, 200))

        # Large prediction badge in the center-top
        badge_text = spoken_text or prediction
        (bw, bh), _ = cv2.getTextSize(badge_text, cv2.FONT_HERSHEY_DUPLEX, 2.5, 4)
        badge_x = (w - bw) // 2
        badge_y = 90

        # Draw semi-transparent background for the badge
        overlay = frame.copy()
        cv2.rectangle(overlay, (badge_x - 20, badge_y - bh - 10), (badge_x + bw + 20, badge_y + 10), (20, 20, 20), -1)
        cv2.addWeighted(overlay, 0.55, frame, 0.45, 0, frame)
        cv2.putText(frame, badge_text, (badge_x, badge_y), cv2.FONT_HERSHEY_DUPLEX, 2.5, label_color, 4)

        # Confidence bar
        if confidence > 0:
            bar_w = int(confidence * (w - 40))
            cv2.rectangle(frame, (20, h - 30), (20 + bar_w, h - 15), label_color, -1)
            cv2.rectangle(frame, (20, h - 30), (w - 20, h - 15), (60, 60, 60), 1)
            cv2.putText(frame, f"Confidence: {confidence*100:.1f}%", (20, h - 38), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (200, 200, 200), 1)

        # Status overlays
        voice_tag = "VOICE ON" if voice_enabled else "VOICE OFF"
        cv2.putText(frame, f"FPS: {int(fps)}", (w - 110, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 0), 2)
        cv2.putText(frame, f"Hands: {len(hands)}  |  {voice_tag}", (20, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        if transcript:
            line = " ".join(transcript[-8:])
            cv2.putText(frame, f"Text: {line}", (20, h - 55), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (220, 220, 220), 1)

        # ── Overlay: Skeleton Frame ──
        cv2.putText(black_frame, badge_text, (badge_x, badge_y), cv2.FONT_HERSHEY_DUPLEX, 2.5, label_color, 4)
        cv2.putText(black_frame, f"FPS: {int(fps)}", (w - 110, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 255, 0), 2)

        cv2.imshow("EZN - Live Detection", frame)
        cv2.imshow("EZN - Skeleton Detection", black_frame)

        key = cv2.waitKey(1) & 0xFF
        if key == ord('q'):
            break
        elif key == ord('v'):
            voice_enabled = not voice_enabled
            print(f"Voice {'enabled' if voice_enabled else 'muted'}.")
        elif key == ord('r'):
            cap.release()
            cv2.destroyAllWindows()
            print("\nRetraining model...")
            if os.path.exists(MODEL_FILE):
                os.remove(MODEL_FILE)
            return  # caller will retrain

    cap.release()
    cv2.destroyAllWindows()


# ─────────────────────────────────────────────────────────
# ENTRYPOINT
# ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    clf = load_or_train_model()
    if clf is not None:
        run_detection(clf)
