import cv2
import numpy as np
import time
from cvzone.HandTrackingModule import HandDetector
from cvzone.PoseModule import PoseDetector

# Define standard skeleton connections for drawing on the black frame
HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),      # Thumb
    (0, 5), (5, 6), (6, 7), (7, 8),      # Index
    (5, 9), (9, 10), (10, 11), (11, 12),  # Middle
    (9, 13), (13, 14), (14, 15), (15, 16),# Ring
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20) # Pinky & Palm base
]

POSE_CONNECTIONS = [
    # Face
    (0, 1), (1, 2), (2, 3), (3, 7),
    (0, 4), (4, 5), (5, 6), (6, 8),
    (9, 10),
    # Torso
    (11, 12), (11, 23), (12, 24), (23, 24),
    # Arms
    (11, 13), (13, 15),
    (12, 14), (14, 16),
    # Legs
    (23, 25), (25, 27), (27, 29), (29, 31), (31, 28),
    (24, 26), (26, 28), (28, 30), (30, 32)
]

def draw_pose_skeleton(img, lmList, color_line=(0, 255, 255), color_node=(0, 255, 0)):
    """Draws pose connections and node circles on the given frame."""
    if not lmList:
        return
    
    # Draw connections
    for connection in POSE_CONNECTIONS:
        p1_idx, p2_idx = connection
        if p1_idx < len(lmList) and p2_idx < len(lmList):
            p1 = lmList[p1_idx]
            p2 = lmList[p2_idx]
            cv2.line(img, (int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1])), color_line, 2)
            
    # Draw landmark nodes
    for lm in lmList:
        cv2.circle(img, (int(lm[0]), int(lm[1])), 4, color_node, -1)

def draw_hand_skeleton(img, lmList, color_line=(255, 0, 255), color_node=(0, 255, 255)):
    """Draws hand connections and node circles on the given frame."""
    if not lmList:
        return
        
    # Draw connections
    for connection in HAND_CONNECTIONS:
        p1_idx, p2_idx = connection
        if p1_idx < len(lmList) and p2_idx < len(lmList):
            p1 = lmList[p1_idx]
            p2 = lmList[p2_idx]
            cv2.line(img, (int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1])), color_line, 2)
            
    # Draw landmark nodes
    for lm in lmList:
        cv2.circle(img, (int(lm[0]), int(lm[1])), 4, color_node, -1)

def extract_features(pose_lmList, hands):
    """
    Constructs a uniform feature vector for Random Forest classifier input.
    - Pose: 33 landmarks * 3 coords (x, y, z) = 99 elements
    - Hand 1: 21 landmarks * 3 coords (x, y, z) = 63 elements
    - Hand 2: 21 landmarks * 3 coords (x, y, z) = 63 elements
    Total: 225 elements. If any landmark is missing, fills with 0.0.
    """
    features = []
    
    # 1. Pose features
    if pose_lmList and len(pose_lmList) == 33:
        for lm in pose_lmList:
            features.extend([lm[0], lm[1], lm[2]])
    else:
        features.extend([0.0] * 99
)
    # 2. Hand 1 features
    if len(hands) >= 1:
        for lm in hands[0]["lmList"]:
            features.extend([lm[0], lm[1], lm[2]])
    else:
        features.extend([0.0] * 63)
        
    # 3. Hand 2 features
    if len(hands) >= 2:
        for lm in hands[1]["lmList"]:
            features.extend([lm[0], lm[1], lm[2]])
    else:
        features.extend([0.0] * 63)
        
    return features

def main():
    # Initialize camera. If 0 fails, user can try other indices (e.g. 1, 2)
    cap = cv2.VideoCapture(0)
    
    # Initialize detectors (running_mode=VIDEO internally)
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
    
    print("Hold 'q' on the image windows to quit.")
    
    prev_time = time.time()
    
    while True:
        ret, frame = cap.read()
        if not ret:
            print("Failed to read from camera. Retrying...")
            time.sleep(0.1)
            continue
            
        # Optional: flip frame for mirror view (makes gestures intuitive)
        frame = cv2.flip(frame, 1)
        
        h, w, c = frame.shape
        black_frame = np.zeros_like(frame)
        
        # 1. Track Pose (draw=False to customize drawing)
        pose_out = pose_detector.findPose(frame, draw=False)
        frame = pose_out[0] if isinstance(pose_out, tuple) else pose_out
        pose_lmList, pose_bboxInfo = pose_detector.findPosition(frame, draw=False)
        
        # 2. Track Hands (draw=False to customize drawing)
        hands, frame = hand_detector.findHands(frame, draw=False, flipType=False)
        
        # 3. Draw Skeletons on both live image feed and the black frame
        # Customize colors for premium visuals (e.g. Neon yellow/cyan/magenta)
        if pose_lmList:
            draw_pose_skeleton(frame, pose_lmList, color_line=(0, 255, 255), color_node=(0, 255, 0))
            draw_pose_skeleton(black_frame, pose_lmList, color_line=(0, 255, 255), color_node=(0, 255, 0))
            
        if hands:
            for i, hand in enumerate(hands):
                color_line = (255, 0, 255) if i == 0 else (255, 128, 0)
                draw_hand_skeleton(frame, hand["lmList"], color_line=color_line, color_node=(0, 255, 255))
                draw_hand_skeleton(black_frame, hand["lmList"], color_line=color_line, color_node=(0, 255, 255))
        
        # 4. Generate Feature Vector
        features = extract_features(pose_lmList, hands)
        
        # 5. Calculate FPS
        curr_time = time.time()
        fps = 1.0 / (curr_time - prev_time)
        prev_time = curr_time
        
        # 6. Premium UI overlays on both frames
        status_text = f"Hands Detected: {len(hands)} | Pose: {'Active' if pose_lmList else 'Searching'}"
        feature_text = f"Feature Vector Size: {len(features)}"
        fps_text = f"FPS: {int(fps)}"
        
        for f in [frame, black_frame]:
            # Draw standard overlays
            cv2.putText(f, status_text, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            cv2.putText(f, feature_text, (20, 70), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            cv2.putText(f, fps_text, (w - 120, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
            
        cv2.imshow("EZN - Live Feed with Skeleton Overlay", frame)
        cv2.imshow("EZN - Isolated Skeleton Space", black_frame)
        
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break
            
    cap.release()
    cv2.destroyAllWindows()

if __name__ == "__main__":
    main()