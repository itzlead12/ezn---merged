import cv2
import numpy as np
import csv
import os
import sys

# Import drawing functions from the same folder's pose_estimation
try:
    from pose_estimation import draw_pose_skeleton, draw_hand_skeleton
except ImportError:
    # Fallback definitions if pose_estimation is not in path
    HAND_CONNECTIONS = [
        (0, 1), (1, 2), (2, 3), (3, 4),
        (0, 5), (5, 6), (6, 7), (7, 8),
        (5, 9), (9, 10), (10, 11), (11, 12),
        (9, 13), (13, 14), (14, 15), (15, 16),
        (13, 17), (0, 17), (17, 18), (18, 19), (19, 20)
    ]
    POSE_CONNECTIONS = [
        (0, 1), (1, 2), (2, 3), (3, 7), (0, 4), (4, 5), (5, 6), (6, 8), (9, 10),
        (11, 12), (11, 23), (12, 24), (23, 24), (11, 13), (13, 15), (12, 14), (14, 16),
        (23, 25), (25, 27), (27, 29), (29, 31), (31, 28), (24, 26), (26, 28), (28, 30), (30, 32)
    ]
    def draw_pose_skeleton(img, lmList, color_line=(0, 255, 255), color_node=(0, 255, 0)):
        if not lmList: return
        for conn in POSE_CONNECTIONS:
            if conn[0] < len(lmList) and conn[1] < len(lmList):
                p1, p2 = lmList[conn[0]], lmList[conn[1]]
                cv2.line(img, (int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1])), color_line, 2)
        for lm in lmList:
            cv2.circle(img, (int(lm[0]), int(lm[1])), 4, color_node, -1)

    def draw_hand_skeleton(img, lmList, color_line=(255, 0, 255), color_node=(0, 255, 255)):
        if not lmList: return
        for conn in HAND_CONNECTIONS:
            if conn[0] < len(lmList) and conn[1] < len(lmList):
                p1, p2 = lmList[conn[0]], lmList[conn[1]]
                cv2.line(img, (int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1])), color_line, 2)
        for lm in lmList:
            cv2.circle(img, (int(lm[0]), int(lm[1])), 4, color_node, -1)

CSV_FILE = "dataset.csv"

def fix_row(row):
    """
    Repairs a row where the label got concatenated with the next row's
    first number (e.g. 'YES257' instead of 'YES' and '257' as separate values).
    Returns a clean list of exactly 226 items (225 features + 1 label).
    """
    fixed = []
    for val in row:
        # Try to float-convert. If it fails, this cell might be 'LABEL123'
        try:
            float(val)
            fixed.append(val)
        except ValueError:
            # Try to split into a label prefix and numeric suffix
            # E.g. 'YES257' -> label='YES', remainder='257'
            import re
            match = re.match(r'^([A-Za-z_]+)([-\d].*)$', val)
            if match:
                label_part = match.group(1)
                num_part = match.group(2)
                fixed.append(num_part)     # push numeric part as a value
                fixed.append(label_part)   # push label to end
            else:
                # Completely non-numeric, treat as label
                fixed.append(val)
    return fixed

def load_dataset():
    if not os.path.exists(CSV_FILE):
        print(f"Error: The dataset file '{CSV_FILE}' was not found in the current directory.")
        return None
        
    raw_rows = []
    with open(CSV_FILE, mode='r') as f:
        reader = csv.reader(f)
        next(reader) # skip header row
        for row in reader:
            if row:
                raw_rows.append(row)

    # Repair and filter rows
    rows = []
    skipped = 0
    for row in raw_rows:
        fixed = fix_row(row)
        rows.append(fixed)
    
    if skipped:
        print(f"Warning: Skipped {skipped} unrecoverable rows.")
    return rows

def parse_row(row):
    """
    Parses a single row from CSV back into:
    - pose_lmList: Pose landmarks list or []
    - hands: list of hand dictionaries with 'lmList' keys
    - label: gesture string
    Returns None if the row is malformed and cannot be parsed.
    """
    # Label is always the last element
    label = row[-1].strip()
    
    # 225 coordinates — must have exactly 225 feature values
    raw_features = row[:-1]
    if len(raw_features) != 225:
        return None
    
    try:
        features = [float(val) for val in raw_features]
    except ValueError:
        return None
    
    # 1. Parse Pose (99 elements)
    pose_features = features[0:99]
    is_pose_empty = all(v == 0.0 for v in pose_features)
    pose_lmList = []
    if not is_pose_empty:
        for i in range(33):
            idx = i * 3
            pose_lmList.append([pose_features[idx], pose_features[idx+1], pose_features[idx+2]])
            
    # 2. Parse Hands
    hands = []
    
    # Hand 1
    h1_features = features[99:162]
    is_h1_empty = all(v == 0.0 for v in h1_features)
    if not is_h1_empty:
        h1_lmList = []
        for i in range(21):
            idx = i * 3
            h1_lmList.append([h1_features[idx], h1_features[idx+1], h1_features[idx+2]])
        hands.append({"lmList": h1_lmList})
        
    # Hand 2
    h2_features = features[162:225]
    is_h2_empty = all(v == 0.0 for v in h2_features)
    if not is_h2_empty:
        h2_lmList = []
        for i in range(21):
            idx = i * 3
            h2_lmList.append([h2_features[idx], h2_features[idx+1], h2_features[idx+2]])
        hands.append({"lmList": h2_lmList})
        
    return pose_lmList, hands, label

def main():
    rows = load_dataset()
    if not rows:
        return
        
    num_rows = len(rows)
    print(f"Loaded {num_rows} frames from '{CSV_FILE}'")
    print("Navigation instructions:")
    print("  - Right Arrow / 'D': Next Frame")
    print("  - Left Arrow / 'A': Previous Frame")
    print("  - 'Q' or Esc: Quit Viewer")
    
    index = 0
    cv2.namedWindow("EZN - Dataset Viewer", cv2.WINDOW_NORMAL)
    
    while True:
        # Check boundary
        index = max(0, min(index, num_rows - 1))
        
        row = rows[index]
        parsed = parse_row(row)
        
        # Create a black canvas matching standard frame sizes
        canvas = np.zeros((480, 640, 3), dtype=np.uint8)
        
        if parsed is None:
            # Malformed row — show an error card
            cv2.putText(canvas, f"Frame: {index + 1} / {num_rows}", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            cv2.putText(canvas, "MALFORMED ROW - cannot parse", (20, 70), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
            cv2.putText(canvas, "Press Left/Right Arrow (or A/D) to browse. Q to exit.", (20, 450), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (180, 180, 180), 1)
        else:
            pose_lmList, hands, label = parsed
            
            # Draw skeletons on canvas
            if pose_lmList:
                draw_pose_skeleton(canvas, pose_lmList, color_line=(0, 255, 255), color_node=(0, 255, 0))
            if hands:
                for i, hand in enumerate(hands):
                    color_line = (255, 0, 255) if i == 0 else (255, 128, 0)
                    draw_hand_skeleton(canvas, hand["lmList"], color_line=color_line, color_node=(0, 255, 255))
                    
            # UI Overlays
            cv2.putText(canvas, f"Frame: {index + 1} / {num_rows}", (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            cv2.putText(canvas, f"Label: {label}", (20, 70), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
            cv2.putText(canvas, "Press Left/Right Arrow (or A/D) to browse. Q to exit.", (20, 450), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (180, 180, 180), 1)
        
        cv2.imshow("EZN - Dataset Viewer", canvas)
        
        # waitKeyEx supports extended codes like arrow keys
        key = cv2.waitKeyEx(0)
        
        # Left Arrow (extended code on Windows/Linux or 'a'/'A')
        if key in [2424832, 65361, ord('a'), ord('A')]:
            if index > 0:
                index -= 1
            else:
                print("Already at the first frame.")
                
        # Right Arrow (extended code on Windows/Linux or 'd'/'D')
        elif key in [2555904, 65363, ord('d'), ord('D')]:
            if index < num_rows - 1:
                index += 1
            else:
                print("Already at the last frame.")
                
        # Escape key or 'q'/'Q'
        elif key in [27, ord('q'), ord('Q')]:
            break
            
    cv2.destroyAllWindows()
    print("Dataset Viewer closed.")

if __name__ == "__main__":
    main()
