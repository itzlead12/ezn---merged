<<<<<<< HEAD
# EZN

AI-powered Ethiopian Sign Language communication platform — real-time translation, Fayda identity, Telebirr payments, and WebRTC calling.

## Quick start

```bash
pip install -r requirements.txt
python app.py
```

Open [http://localhost:5000](http://localhost:5000).

Copy `.env.example` to `.env` and set Google OAuth credentials if you want Google sign-in.

All app data lives in one SQLite file: `instance/ezn.db` (users, tokens, calls, signals, transactions). It is created automatically on first run.

## Demo accounts

Seed users are email-verified. Default password is documented only in `db.py` seed comments.

| Email | Role |
|-------|------|
| haileab@ezn.com | Frontend |
| kaleab@ezn.com | Lead |
| natnael@ezn.com | Mobile |
| yohannes@ezn.com | AI/ML |

## Feature map

| Area | Routes |
|------|--------|
| Landing | `/` |
| Auth | `/register`, `/login`, `/verify/...`, `/forgot-password` |
| Profile | `/profile`, `/profile/edit`, `/profile/password` |
| Verification | `/verify`, `/verify/fayda`, `/verify/telebirr` |
| Packages | `/packages`, `/billing` |
| Contacts | `/contacts` |
| Calls | `/call/<user_id>`, `/call/room/<id>`, `/calls` |

Mock OTP for Fayda & Telebirr: `123456`.
=======
# Ezn (እዝን) — AI-Powered Ethiopian Sign Language Communication Platform

## 1. Overview

**Ezn** (Ge'ez for "ear") is an AI-powered accessibility platform designed to close the communication gap between Deaf and hearing Ethiopians through real-time, two-way translation of Ethiopian Sign Language (EthSL). The platform translates hand gestures into text and speech, and (long-term) spoken language back into sign, giving the Deaf community independent, dignified access to essential services — banks, hospitals, schools, and government offices — without depending on scarce human interpreters.

This README serves as the primary context document for AI models, contributors, and future development work on the project. It covers the problem, solution architecture, tech stack, feature roadmap, and ML model design.

---

## 2. Problem Statement

Over one million Deaf individuals in Ethiopia face daily exclusion from essential services due to:

- A severe shortage of certified Ethiopian Sign Language (EthSL) interpreters
- No on-site infrastructure at banks, hospitals, courts, or government offices to communicate with Deaf citizens
- Generic sign language translation tools failing because **EthSL has its own distinct spatial and grammatical syntax** — it cannot be translated word-for-word from spoken Amharic, Afaan Oromoo, or English

Ezn solves this structural isolation with an automated, low-latency AI translation pipeline that recognizes EthSL gestures in real time and converts them into text and speech, with a long-term goal of full two-way communication.

---

## 3. Project Goals

- Build the first AI-based EthSL recognition system (real-time sign-to-text/speech)
- Make institutional deployment (hospitals, banks, schools, government offices) simple and low-cost
- Eventually support two-way communication (speech-to-sign via 3D avatar)
- Serve as the foundation for a scalable, publishable research contribution (potential SLTAT workshop / arXiv preprint) alongside the product
- Expand beyond EthSL to regional Ethiopian sign dialects and East African sign languages long-term

---

## 4. Tech Stack (Current Build Scope)

| Layer | Technology |
|---|---|
| Frontend | HTML, CSS, JavaScript |
| Backend | Flask (Python) |
| Computer Vision | MediaPipe (via cvzone), OpenCV (cv2) |
| Sign Classification Model | Standard supervised ML model (e.g. Random Forest / SVM / lightweight neural net trained on extracted hand landmarks) |
| Data Format | Hand landmark coordinates extracted per frame via MediaPipe Hands |

### Why this stack
- MediaPipe Hands provides fast, reliable 21-point hand landmark detection without needing a custom-trained detector
- cvzone simplifies MediaPipe's landmark extraction and drawing utilities on top of OpenCV
- A lightweight ML classifier (not a deep CV model from scratch) keeps training and inference fast, which is realistic for hackathon/MVP timelines and small EthSL datasets
- Flask keeps the backend simple and fast to iterate on, serving both the web interface and the model inference endpoint

---

## 5. Core System Architecture (MVP Scope)

```
[Camera Feed] 
     -> [OpenCV frame capture]
     -> [MediaPipe Hands landmark extraction]
     -> [Feature vector: 21 landmarks x (x, y, z)]
     -> [Trained ML classifier: sign -> label]
     -> [Flask backend: label -> word/sentence mapping]
     -> [Frontend: display translated text, optional TTS speech output]
```

### Data Pipeline
1. Capture live video frames from webcam via OpenCV
2. Run MediaPipe Hands on each frame to extract 21 hand landmarks (x, y, z coordinates)
3. Normalize landmark coordinates (scale/translation invariant) to handle different hand sizes/distances from camera
4. Feed the normalized feature vector into the trained classifier
5. Classifier outputs a predicted sign label
6. Backend maps sign label sequences into coherent words/sentences
7. Frontend displays the translated text in real time, with optional text-to-speech output

### Model Training Approach
- Collect a labeled dataset of EthSL hand signs (each sample = landmark feature vector + label)
- Train a standard ML classifier (Random Forest to start — fast, interpretable, works well on structured landmark data; can later upgrade to a neural network if dataset grows)
- Evaluate using train/test split, track accuracy per sign class
- Iterate: expand dataset, refine normalization, tune model as needed

---

## 6. Feature List

### MVP / Hackathon Build (Core)
- Real-time EthSL hand sign detection using MediaPipe + OpenCV
- ML-based sign classification (Random Forest or similar)
- Sign-to-text translation displayed on a simple Flask-served web interface
- Basic text-to-speech output for translated signs

### Near-Term Additions
- Expand from isolated signs to sequences (building toward full sentence-level translation)
- Improve classification accuracy with a larger, more diverse EthSL dataset
- Add support for multiple hands / two-handed signs
- Offline/low-bandwidth mode for limited connectivity areas
- Basic user interface polish (Inter font, clean modern layout)

### Institutional Deployment Features
- Institutional operator dashboard (for bank tellers, hospital receptionists, government clerks) to open a translation session on demand
- Hospital/government office kiosk deployment mode
- School deployment pilot with a teacher dashboard for tracking student engagement

### Platform / Infrastructure Features (Long-Term Vision)
- Speech-to-EthSL 3D avatar translation (two-way communication) — likely a seq2seq/transformer model mapping speech/text to sign gloss, then to skeletal animation
- Interactive meetings engine (WebRTC-based, multi-party live video + parallel sign delivery + live transcripts)
- Expressive, natural local speech synthesis (not robotic TTS)
- Fayda National ID integration for verified user/institutional accounts (e-KYC)
- Telebirr payment integration for B2B subscription billing and micro-payments
- Native Android and iOS apps
- Custom translation model APIs/SDK for third-party developers
- On-premise secure isolated instances for sensitive enterprise/government clients
- Scalability roadmap: EthSL → regional Ethiopian sign dialects → East African sign languages

---

## 7. Business Model Context (for reference)

- **Revenue streams:** B2B SaaS (per-seat/per-branch licensing for hospitals, banks, gov offices), B2G contracts, freemium consumer app, custom API/SDK licensing
- **Distribution channels:** Ethio Telecom partnership, school partnerships (e.g. gheero), direct B2B sales
- **Key value proposition:** Replaces scarce, high-cost human interpreters with a scalable, dignified, independent AI-driven communication tool

---

## 8. Research Angle (Parallel Track)

Separately from the product build, there is an active effort to scope Ezn's core sign-recognition work into a publishable research contribution — specifically around AI-based skeleton motion generation for EthSL using a seq2seq/transformer model, targeting the SLTAT workshop with an arXiv preprint. This research track is independent from the MVP build described above but shares the same underlying problem space (EthSL recognition/generation) and may eventually inform the platform's more advanced two-way translation features.

---

## 9. Current Development Priorities

1. Build and validate the core MediaPipe + OpenCV + ML classifier pipeline for isolated EthSL hand signs
2. Get a working end-to-end demo: camera → landmark extraction → classification → displayed text (+ TTS)
3. Expand the labeled EthSL dataset for better accuracy and sign coverage
4. Layer on institutional/deployment-context features (dashboard, kiosk mode) for pitch and demo purposes
5. Treat two-way (speech-to-sign avatar), Fayda, Telebirr, and mobile apps as roadmap items beyond the initial MVP, to be built incrementally
>>>>>>> johnson
