# EZN (እዝን) — Ethiopian Sign Language, understood in real time

**EZN** (Ge’ez for “ear”) is an AI accessibility platform that bridges Deaf and hearing Ethiopians through live video calls with Ethiopian Sign Language (EthSL) translation.

- **Deaf users** sign → the system turns signs into text + speech for the hearing peer  
- **Hearing users** speak → keywords drive sign avatar clips the Deaf peer can see  

Built for institutions (hospitals, banks, schools, government) and everyday peer-to-peer calls—without waiting for a scarce human interpreter every time.

---

## The problem

Over a million Deaf people in Ethiopia are shut out of daily services because:

- Certified EthSL interpreters are scarce  
- Banks, clinics, courts, and offices rarely have on-site signing support  
- Generic “sign language” tools fail: **EthSL has its own grammar and spatial structure**—it is not word-for-word Amharic or English  

EZN attacks that gap with real-time vision, WebRTC calling, and Ethiopia-native identity + payments (Fayda + Telebirr).

---

## What it does today

| Capability | How it works |
|---|---|
| **Roles at signup** | Users choose **Deaf** or **Hearing**—this picks their in-call tools |
| **Sign → speech** | Deaf side: pose + hand landmarks → RF classifier → captions + TTS for the peer |
| **Speech → avatar** | Hearing side: speech recognition → keyword match → clip from `static/avatar_clips/` |
| **Video calls** | WebRTC (offer / answer / ICE) over Flask signaling; TURN via Metered for cross-network |
| **Identity** | Fayda mock verification |
| **Payments** | Telebirr mock verification + minute packages |
| **Auth** | Email/password (no signup email gate); forgot-password still emails a reset link |

Longer term: richer EthSL vocabulary, full speech→sign avatar pipeline, and institutional analytics.

---

## Architecture (simplified)

```
Deaf peer camera
    → WebRTC media
    → JPEG frames → /api/translate/predict
    → MediaPipe / cvzone landmarks + Random Forest (YES/NO demo vocab)
    → caption + TTS → hearing peer

Hearing peer mic
    → browser speech recognition → /api/avatar/resolve
    → keyword → static/avatar_clips/<keyword>.mp4
    → avatar signal → Deaf peer plays clip
```

**Stack:** Flask · HTML/CSS/JS · SQLite · MediaPipe/cvzone · scikit-learn · OpenCV · WebRTC · Metered TURN · Fayda/Telebirr mocks

---

## Quick start

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -r requirements.txt

copy .env.example .env   # or: cp .env.example .env
# Edit .env: SECRET_KEY, and for remote demos BASE_URL + METERED_* (see below)

python app.py
```

Open [http://localhost:5000](http://localhost:5000).

SQLite DB is created automatically at `instance/ezn.db`.

### Demo accounts

Password for all seeds: `password123`

| Email | Call role |
|-------|-----------|
| `yohannes@ezn.com` | **Deaf** (sign → speech) |
| `kaleab@ezn.com` | **Hearing** (speech → avatar) |
| `haileab@ezn.com` | Hearing |
| `natnael@ezn.com` | Hearing |

Seeds are Fayda/Telebirr verified with call minutes so you can dial immediately.

Mock OTP for Fayda & Telebirr: `123456`.

---

## Remote demos (ngrok + TURN)

Anyone outside your LAN needs:

1. **ngrok** (or similar) tunneling `localhost:5000`  
2. Both peers open the **same HTTPS ngrok URL**  
3. A **Metered TURN** API key so media works across different networks  

In `.env`:

```env
BASE_URL=https://your-subdomain.ngrok-free.app
METERED_TURN_API_KEY=your_key
METERED_DOMAIN=ezn.metered.live
```

Get a free TURN key: [Metered Open Relay](https://www.metered.ca/tools/openrelay/).

ngrok only exposes the website/signaling. **Video still needs TURN** when peers are on different networks.

---

## Speech → avatar clips (CLI)

Drop EthSL clips into `static/avatar_clips/` named by keyword (`yes.mp4`, `no.mp4`, `hello.mp4`, …).

```bash
python -m services.avatar_keyword --list
python -m services.avatar_keyword --text "yes please" --play
python -m services.avatar_keyword   # mic listen → play matching clip
```

---

## Main routes

| Area | Paths |
|------|--------|
| Landing | `/` |
| Auth | `/register`, `/login`, `/forgot-password`, `/reset-password/...` |
| App | `/dashboard`, `/profile`, `/contacts` |
| Verify | `/verify`, `/verify/fayda`, `/verify/telebirr` |
| Billing | `/packages`, `/billing` |
| Calls | `/call/<user_id>`, `/call/room/<id>`, `/calls` |
| APIs | `/api/translate/predict`, `/api/avatar/resolve`, `/api/calls/<id>/signal` |

---

## Project layout (high level)

```
app.py                 # Flask factory
config.py              # env config
db.py                  # SQLite schema + seed users
blueprints/            # auth, calls, contacts, profile, …
services/              # translate, avatar_keyword, webrtc_ice, Fayda/Telebirr, …
static/                # CSS/JS, avatar_clips, images
templates/             # landing + app UI
Data Collection/       # EthSL collection + RF train/detect scripts
instance/ezn.db        # local database (gitignored)
```

---

## Team

| Name | Focus |
|------|--------|
| Paulos Berihun | Backend |
| Kaleab Mekasha | Frontend |
| Yohannes Samuel | ML & CV |
| Natnael Mequanent | Mobile |
| Haileab Mulugetea | CV |

---

## License / hackathon note

Built for the Cursor AI Hackathon 2026 as a research + product prototype for EthSL accessibility in Ethiopia. Vocabulary and avatar coverage are intentionally expandable—start with real clips and more labeled landmark data.
