import os
import sys
import time
import base64
import json
import requests
import cv2
import numpy as np

# Add the CESLR directory to path so imports work correctly
CESLR_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "OpenSource Softwares", "CESLR"))
if CESLR_DIR not in sys.path:
    sys.path.insert(0, CESLR_DIR)

import torch
from collections import OrderedDict
import utils
from slr_network import SLRModel
from utils import video_augmentation
from cvzone.HandTrackingModule import HandDetector
from cvzone.PoseModule import PoseDetector

# CONFIG
MODEL_PATH = os.path.join(CESLR_DIR, "work_dir", "baseline_res18", "dev_45.20_epoch12_model.pt") # placeholder path
DICT_PATH = os.path.join(CESLR_DIR, "preprocess", "CESLR", "gloss_dict.npy")

# Import modular helper drawing functions from local pose_estimation
from pose_estimation import draw_pose_skeleton, draw_hand_skeleton


def initialize_model():
    """Checks if dictionary and model checkpoints exist, loads the model."""
    if not os.path.exists(DICT_PATH):
        print(f"Error: Dictionary not found at '{DICT_PATH}'.")
        return None, None

    gloss_dict = np.load(DICT_PATH, allow_pickle=True).item()

    if not os.path.exists(MODEL_PATH):
        print(f"Warning: Model checkpoint '{MODEL_PATH}' not found.")
        print("Please train a model or place your trained dev_xxx_model.pt checkpoint in that directory.")
        return None, gloss_dict

    print(f"Loading CESLR checkpoint from {MODEL_PATH}...")
    device = utils.GpuDataParallel()
    device.set_device(0)

    model = SLRModel(
        num_classes=len(gloss_dict) + 1, 
        c2d_type='resnet18',
        conv_type=2, 
        use_bn=1, 
        gloss_dict=gloss_dict,
        loss_weights={'SeqCTC': 1.0},
        weight_norm=False, 
        share_classifier=False
    )
    
    state_dict = torch.load(MODEL_PATH, map_location='cpu', weights_only=False)['model_state_dict']
    state_dict = OrderedDict([(k.replace('.module', ''), v) for k, v in state_dict.items()])
    model.load_state_dict(state_dict, strict=True)
    model = model.to(device.output_device)
    model.eval()

    print("CESLR Model loaded successfully.")
    return model, gloss_dict


def translate_frames(model, img_list):
    """
    Translates a list of RGB frames (each 256x256) into a sequence of Amharic glosses.
    Returns: string sentence (Amharic glosses joined by spaces)
    """
    if model is None:
        return "Model not loaded"

    # Same transform the dataloader uses for dev/test.
    transform = video_augmentation.Compose([
        video_augmentation.CenterCrop(224),
        video_augmentation.ToTensor(),
    ])
    vid, _ = transform(img_list, None, None)
    vid = (vid.float() / 127.5 - 1).unsqueeze(0)

    # Pad to the temporal receptive field of the 1D conv stack
    left_pad, last_stride, total_stride = 0, 1, 1
    for ks in ['K5', 'P2', 'K5', 'P2']:
        if ks[0] == 'K':
            left_pad = left_pad * last_stride + (int(ks[1]) - 1) // 2
        else:
            last_stride = int(ks[1])
            total_stride *= last_stride
    
    max_len = vid.size(1)
    video_length = torch.LongTensor(
        [int(np.ceil(max_len / total_stride)) * total_stride + 2 * left_pad]
    )
    right_pad = int(np.ceil(max_len / total_stride)) * total_stride - max_len + left_pad
    padded_len = max_len + left_pad + right_pad
    
    vid = torch.cat((
        vid[0, 0][None].expand(left_pad, -1, -1, -1),
        vid[0],
        vid[0, -1][None].expand(padded_len - vid.size(1) - left_pad, -1, -1, -1),
    ), dim=0).unsqueeze(0)

    device = utils.GpuDataParallel()
    device.set_device(0)

    with torch.no_grad():
        ret = model(device.data_to_device(vid), device.data_to_device(video_length))

    glosses = [g for g, _ in ret['recognized_sents'][0]]
    return " ".join(glosses) if glosses else ""


def main():
    model, gloss_dict = initialize_model()

    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("Error: Could not open camera.")
        return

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

    print("\n" + "=" * 60)
    print("           EZN - CONTINUOUS ETHSL TRANSLATION (CESLR)")
    print("=" * 60)
    print("Instructions:")
    print("  - Running continuously on a sliding temporal window of your camera stream.")
    print("  - Press 'q' or 'ESC' to quit.")
    print("=" * 60 + "\n")

    # Sliding window configuration
    # ResNet18 -> BiLSTM can process varying frame lengths.
    # We will keep a sliding buffer of the last 60 frames (approx. 2 seconds at 30 FPS)
    # and perform inference every 15 frames (approx. 0.5s updates).
    WINDOW_SIZE = 60
    INFERENCE_INTERVAL = 15
    
    frame_buffer = []
    current_translation = "Waiting for input..."
    frame_count = 0
    inference_time = 0.0
    prev_time = time.time()

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        frame = cv2.flip(frame, 1)
        h, w, _ = frame.shape
        display_frame = frame.copy()

        # Track pose and hands
        pose_out = pose_detector.findPose(frame, draw=False)
        frame = pose_out[0] if isinstance(pose_out, tuple) else pose_out
        pose_lmList, _ = pose_detector.findPosition(frame, draw=False)
        hands, frame = hand_detector.findHands(frame, draw=False, flipType=False)

        # Draw skeletons on the display frame
        if pose_lmList:
            draw_pose_skeleton(display_frame, pose_lmList, color_line=(0, 255, 255), color_node=(0, 255, 0))
        if hands:
            for i, hand in enumerate(hands):
                c = (255, 0, 255) if i == 0 else (255, 128, 0)
                draw_hand_skeleton(display_frame, hand["lmList"], color_line=c, color_node=(0, 255, 255))

        # Add current frame to sliding buffer
        resized = cv2.resize(frame, (256, 256))
        rgb_frame = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        frame_buffer.append(rgb_frame)
        
        # Maintain window size
        if len(frame_buffer) > WINDOW_SIZE:
            frame_buffer.pop(0)

        frame_count += 1

        # Run inference at intervals if we have a full buffer window
        if frame_count % INFERENCE_INTERVAL == 0 and len(frame_buffer) == WINDOW_SIZE:
            if model is not None:
                t0 = time.time()
                current_translation = translate_frames(model, frame_buffer)
                inference_time = time.time() - t0
                if not current_translation.strip():
                    current_translation = "(no glosses predicted)"
            else:
                current_translation = "(Model checkpoint not found)"

        # Calculate FPS
        curr_time = time.time()
        fps = 1.0 / max(curr_time - prev_time, 1e-6)
        prev_time = curr_time

        # UI Overlays
        # Text background for readability
        overlay = display_frame.copy()
        cv2.rectangle(overlay, (10, 10), (w - 10, 95), (15, 15, 15), -1)
        cv2.addWeighted(overlay, 0.6, display_frame, 0.4, 0, display_frame)

        # Draw current translation
        cv2.putText(display_frame, f"Prediction: {current_translation}", (25, 45), 
                    cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 255, 100), 2)
        cv2.putText(display_frame, f"Inference latency: {inference_time*1000:.0f}ms | Buffer: {len(frame_buffer)} frames", 
                    (25, 80), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (200, 200, 200), 1)
        
        # Small stats corner
        cv2.putText(display_frame, f"FPS: {int(fps)}", (w - 110, h - 25), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 1)
        cv2.putText(display_frame, "Continuous CESLR Mode (Press Q to exit)", (20, h - 25), 
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (160, 160, 160), 1)

        cv2.imshow("EZN - CESLR Translator", display_frame)

        key = cv2.waitKey(1) & 0xFF
        if key in [ord('q'), 27]:
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
