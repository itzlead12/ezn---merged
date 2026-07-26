import cv2
import numpy as np
import csv
import os
import time
from cvzone.HandTrackingModule import HandDetector
from cvzone.PoseModule import PoseDetector

# Import modular helper drawing and extraction functions from pose_estimation
from pose_estimation import draw_pose_skeleton, draw_hand_skeleton, extract_features

CSV_FILE = "dataset.csv"

def main():
    print("=" * 60)
    print("                EZN - GESTURE LANDMARK COLLECTION")
    print("=" * 60)
    
    # Prompt the user for the class label
    label = input("Enter the sign/gesture label you want to collect (e.g. HELLO, YES, NO): ").strip().upper()
    if not label:
        print("Label cannot be empty. Exiting.")
        return
        
    print(f"\nCollecting landmarks for label: '{label}'")
    print("Instructions:")
    print("  - HOLD 's' key on your keyboard to start writing coordinate rows.")
    print("  - Release 's' to pause collection.")
    print("  - Press 'q' to quit.")
    print("-" * 60)

    # Initialize CSV header if file doesn't exist
    if not os.path.exists(CSV_FILE):
        header = [f"pixel_{i}" for i in range(225)] + ["label"]
        with open(CSV_FILE, mode='w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(header)
        print(f"Created new dataset file: '{CSV_FILE}' with 225 features header.")
    else:
        print(f"Appending to existing dataset file: '{CSV_FILE}'")

    # Initialize video capture
    cap = cv2.VideoCapture(0)
    
    # Initialize detectors (same configurations as pose_estimation.py)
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

    count = 0
    prev_time = time.time()

    while True:
        ret, frame = cap.read()
        if not ret:
            print("Webcam frame read failure. Retrying...")
            time.sleep(0.1)
            continue

        # Flip for mirror display
        frame = cv2.flip(frame, 1)
        h, w, c = frame.shape
        black_frame = np.zeros_like(frame)

        # Track Pose and Hands (draw=False to customize overlays)
        pose_out = pose_detector.findPose(frame, draw=False)
        frame = pose_out[0] if isinstance(pose_out, tuple) else pose_out
        pose_lmList, _ = pose_detector.findPosition(frame, draw=False)
        hands, frame = hand_detector.findHands(frame, draw=False, flipType=False)

        # Draw Skeletons
        if pose_lmList:
            draw_pose_skeleton(frame, pose_lmList, color_line=(0, 255, 255), color_node=(0, 255, 0))
            draw_pose_skeleton(black_frame, pose_lmList, color_line=(0, 255, 255), color_node=(0, 255, 0))
            
        if hands:
            for i, hand in enumerate(hands):
                color_line = (255, 0, 255) if i == 0 else (255, 128, 0)
                draw_hand_skeleton(frame, hand["lmList"], color_line=color_line, color_node=(0, 255, 255))
                draw_hand_skeleton(black_frame, hand["lmList"], color_line=color_line, color_node=(0, 255, 255))

        # Extract 225-element features list
        features = extract_features(pose_lmList, hands)

        # Check keypresses (Wait 1ms)
        key = cv2.waitKey(1) & 0xFF
        is_saving = False

        # If 's' key is pressed, append the feature vector to CSV
        if key == ord('s'):
            is_saving = True
            with open(CSV_FILE, mode='a', newline='') as f:
                writer = csv.writer(f)
                writer.writerow(features + [label])
            count += 1

        # Calculate FPS
        curr_time = time.time()
        fps = 1.0 / (curr_time - prev_time)
        prev_time = curr_time

        # Render overlays
        status_text = f"Label: {label} | Saved Count: {count}"
        fps_text = f"FPS: {int(fps)}"
        
        # Overlay visual feedback on both streams
        for f in [frame, black_frame]:
            # Highlight border red if saving
            if is_saving:
                cv2.rectangle(f, (0, 0), (w, h), (0, 0, 255), 10)
                cv2.putText(f, "RECORDING...", (20, h - 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
            
            cv2.putText(f, status_text, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            cv2.putText(f, fps_text, (w - 120, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

        cv2.imshow("Collection - Camera Feed", frame)
        cv2.imshow("Collection - Skeleton", black_frame)

        if key == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()
    print("\n" + "=" * 60)
    print(f"Data collection ended. Captured {count} frames for '{label}'.")
    print(f"Total dataset path: '{os.path.abspath(CSV_FILE)}'")
    print("=" * 60)

if __name__ == "__main__":
    main()
