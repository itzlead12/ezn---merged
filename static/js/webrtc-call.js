/**
 * EZN WebRTC call client — signaling via Flask poll/post routes.
 * Includes ICE candidate queuing, remote audio unlock, captions, and
 * in-call hand tracking + sign→text→voice via /api/translate/predict.
 */
(function () {
  const cfg = window.EZN_CALL;
  if (!cfg) return;

  const localVideo = document.getElementById("local-video");
  const remoteVideo = document.getElementById("remote-video");
  const statusEl = document.getElementById("call-status");
  const timerEl = document.getElementById("call-timer");
  const balanceEl = document.getElementById("call-balance");
  const muteBtn = document.getElementById("btn-mute");
  const camBtn = document.getElementById("btn-camera");
  const endBtn = document.getElementById("btn-end");
  const translateBtn = document.getElementById("btn-translate");
  const avatarBtn = document.getElementById("btn-avatar");
  const captionEl = document.getElementById("call-caption");
  const localCaptionEl = document.getElementById("local-caption");
  const handsCanvas = document.getElementById("hands-canvas");
  const handsBadge = document.getElementById("hands-badge");
  const modelSelect = document.getElementById("model-select");
  const transcriptWrap = document.getElementById("sign-transcript");
  const transcriptBody = document.getElementById("sign-transcript-body");
  const summaryModal = document.getElementById("summary-modal");
  const summaryBody = document.getElementById("summary-body");
  const avatarStage = document.getElementById("avatar-stage");
  const avatarVideo = document.getElementById("avatar-video");
  const avatarLabel = document.getElementById("avatar-label");

  const iceServers =
    Array.isArray(cfg.iceServers) && cfg.iceServers.length
      ? cfg.iceServers
      : [
          { urls: "stun:stun.l.google.com:19302" },
          { urls: "stun:stun1.l.google.com:19302" },
        ];
  const userRole = String(cfg.role || "");
  let pc = null;
  let localStream = null;
  let ended = false;
  let connected = false;
  let muted = false;
  let cameraOff = false;
  let remainingSeconds = Math.max(0, (cfg.remainingMinutes || 0) * 60);
  let tickTimer = null;
  let pollTimer = null;
  let polling = false;
  let pendingIce = [];
  let remoteReady = false;
  let iceRestartTried = false;
  let translateOn = false;
  let translateBusy = false;
  let translateTimer = null;
  let avatarOn = false;
  let avatarBusy = false;
  let speechRec = null;
  let activeModel = "rf";
  let lastSpokenLabel = "";
  let lastSpokenAt = 0;
  let lastCaptionSent = "";
  let lastCaptionAt = 0;
  let lastAvatarKeyword = "";
  let lastAvatarAt = 0;
  const transcriptLines = [];
  const captureCanvas = document.createElement("canvas");

  function setStatus(text) {
    if (statusEl) statusEl.textContent = text;
  }

  function formatMMSS(totalSeconds) {
    const s = Math.max(0, Math.floor(totalSeconds));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return String(m).padStart(2, "0") + ":" + String(r).padStart(2, "0");
  }

  function updateTimerUI() {
    if (timerEl) timerEl.textContent = formatMMSS(remainingSeconds);
    if (balanceEl) {
      const mins = Math.ceil(remainingSeconds / 60);
      balanceEl.textContent = mins + " min left";
    }
  }

  function startCountdown() {
    if (tickTimer) return;
    updateTimerUI();
    tickTimer = setInterval(function () {
      if (!connected || ended) return;
      remainingSeconds -= 1;
      updateTimerUI();
      if (remainingSeconds <= 0) {
        setStatus("Minutes exhausted");
        endCall("completed");
      }
    }, 1000);
  }

  function showCaption(text, local) {
    const el = local ? localCaptionEl : captionEl;
    if (!el) return;
    if (!text) {
      el.textContent = "";
      el.classList.add("hidden");
      return;
    }
    el.textContent = text;
    el.classList.remove("hidden");
  }

  function pushTranscript(text) {
    if (!text || !transcriptBody || !transcriptWrap) return;
    if (transcriptLines[transcriptLines.length - 1] === text) return;
    transcriptLines.push(text);
    if (transcriptLines.length > 6) transcriptLines.shift();
    transcriptBody.textContent = transcriptLines.join(" · ");
    transcriptWrap.classList.remove("hidden");
  }

  function speakText(text) {
    if (!text || !window.speechSynthesis) return;
    const now = Date.now();
    if (text === lastSpokenLabel && now - lastSpokenAt < 1800) return;
    lastSpokenLabel = text;
    lastSpokenAt = now;
    try {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.rate = 1.0;
      window.speechSynthesis.speak(u);
    } catch (_) {
      /* ignore */
    }
  }

  function clearHandsOverlay() {
    if (!handsCanvas) return;
    const ctx = handsCanvas.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, handsCanvas.width, handsCanvas.height);
    if (handsBadge) handsBadge.classList.add("hidden");
  }

  function drawHands(tracking, frameW, frameH) {
    if (!handsCanvas) return;
    const ctx = handsCanvas.getContext("2d");
    if (!ctx) return;

    const hands = (tracking && tracking.hands) || [];
    const w = handsCanvas.width;
    const h = handsCanvas.height;
    ctx.clearRect(0, 0, w, h);

    if (!hands.length || !frameW || !frameH) {
      if (handsBadge) handsBadge.classList.add("hidden");
      return;
    }

    if (handsBadge) handsBadge.classList.remove("hidden");
    const sx = w / frameW;
    const sy = h / frameH;

    hands.forEach(function (hand) {
      const pts = hand.points || [];
      const conns = hand.connections || [];
      const isLeft = String(hand.type || "").toLowerCase() === "left";
      const stroke = isLeft ? "#5eead4" : "#fbbf24";
      const fill = isLeft ? "#14b8a6" : "#f59e0b";

      ctx.strokeStyle = stroke;
      ctx.lineWidth = 2;
      ctx.lineCap = "round";
      conns.forEach(function (pair) {
        const a = pts[pair[0]];
        const b = pts[pair[1]];
        if (!a || !b) return;
        ctx.beginPath();
        ctx.moveTo(a[0] * sx, a[1] * sy);
        ctx.lineTo(b[0] * sx, b[1] * sy);
        ctx.stroke();
      });

      pts.forEach(function (p, idx) {
        ctx.beginPath();
        ctx.fillStyle = idx === 0 ? "#fff" : fill;
        ctx.arc(p[0] * sx, p[1] * sy, idx === 0 ? 3.5 : 2.2, 0, Math.PI * 2);
        ctx.fill();
      });
    });
  }

  function confidenceThreshold() {
    return activeModel === "gemini" ? 0.35 : 0.45;
  }

  function translateIntervalMs() {
    return activeModel === "gemini" ? 2200 : 450;
  }

  async function loadModels() {
    if (!cfg.modelsUrl || !modelSelect) return;
    try {
      const res = await fetch(cfg.modelsUrl);
      const data = await res.json();
      if (!data.ok) return;
      activeModel = data.active || "rf";
      modelSelect.innerHTML = "";
      (data.models || []).forEach(function (m) {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = m.available ? m.name : m.name + " (unavailable)";
        opt.disabled = !m.available;
        if (m.id === activeModel) opt.selected = true;
        modelSelect.appendChild(opt);
      });
    } catch (err) {
      console.warn("models load failed", err);
    }
  }

  async function switchModel(modelId) {
    if (!cfg.modelsUrl || !modelId) return;
    activeModel = modelId;
    try {
      await fetch(cfg.modelsUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: modelId }),
      });
    } catch (_) {
      /* local switch still applies on next predict */
    }
    if (translateOn) {
      stopTranslateLoop(true);
      startTranslateLoop();
      setStatus("Sign translation · " + modelId);
    }
  }

  async function flushIce() {
    if (!pc || !remoteReady) return;
    const queue = pendingIce.splice(0, pendingIce.length);
    for (const candidate of queue) {
      try {
        await pc.addIceCandidate(candidate);
      } catch (err) {
        console.warn("ICE flush error", err);
      }
    }
  }

  async function ensureMedia() {
    if (localStream) return localStream;
    localStream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    if (localVideo) {
      localVideo.srcObject = localStream;
      localVideo.muted = true;
      localVideo.playsInline = true;
      localVideo.play().catch(function () {});
    }
    return localStream;
  }

  function unlockRemoteAudio() {
    if (!remoteVideo) return;
    remoteVideo.muted = false;
    const p = remoteVideo.play();
    if (p && typeof p.catch === "function") {
      p.catch(function () {
        setStatus("Tap screen to enable audio");
      });
    }
  }

  function createPeer() {
    pc = new RTCPeerConnection({ iceServers: iceServers });
    pendingIce = [];
    remoteReady = false;

    pc.onicecandidate = function (event) {
      if (event.candidate) {
        postSignal("ice", event.candidate.toJSON());
      }
    };

    pc.ontrack = function (event) {
      if (remoteVideo) {
        const stream = event.streams[0] || new MediaStream([event.track]);
        remoteVideo.srcObject = stream;
        unlockRemoteAudio();
      }
      setStatus("Connected");
    };

    pc.onconnectionstatechange = function () {
      const state = pc.connectionState;
      if (state === "connected") {
        onConnected();
        unlockRemoteAudio();
      } else if (state === "failed") {
        if (!iceRestartTried && cfg.isCaller && pc.restartIce) {
          iceRestartTried = true;
          setStatus("ICE failed — retrying via relay…");
          retryIceAsCaller();
          return;
        }
        setStatus("Connection failed (network / NAT)");
        endCall("failed");
      } else if (state === "disconnected") {
        setStatus("Reconnecting…");
      }
    };

    pc.oniceconnectionstatechange = function () {
      const state = pc.iceConnectionState;
      if (state === "connected" || state === "completed") {
        onConnected();
      } else if (state === "failed" && !iceRestartTried && cfg.isCaller) {
        iceRestartTried = true;
        setStatus("ICE failed — retrying via relay…");
        retryIceAsCaller();
      }
    };

    return pc;
  }

  async function retryIceAsCaller() {
    if (!pc || ended || !cfg.isCaller) return;
    try {
      const offer = await pc.createOffer({ iceRestart: true });
      await pc.setLocalDescription(offer);
      await postSignal("offer", {
        type: pc.localDescription.type,
        sdp: pc.localDescription.sdp,
      });
    } catch (err) {
      console.warn("ICE restart failed", err);
      setStatus("Connection failed");
      endCall("failed");
    }
  }

  async function onConnected() {
    if (connected) return;
    connected = true;
    setStatus("Connected");
    startCountdown();
    unlockRemoteAudio();
    try {
      await fetch(cfg.connectedUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
    } catch (_) {
      /* non-fatal */
    }
  }

  async function postSignal(type, payload) {
    try {
      const res = await fetch(cfg.signalUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ type: type, payload: payload }),
      });
      if (!res.ok) {
        let msg = "Signal " + type + " failed (" + res.status + ")";
        try {
          const data = await res.json();
          if (data && data.error) msg = data.error;
        } catch (_) {
          /* ignore */
        }
        console.warn(msg);
        if (type === "offer" || type === "answer") {
          setStatus(msg);
        }
        return false;
      }
      return true;
    } catch (err) {
      console.warn("signal post failed", err);
      if (type === "offer" || type === "answer") {
        setStatus("Could not reach signaling server");
      }
      return false;
    }
  }

  async function handleSignal(signal) {
    if (!pc) return;
    try {
      if (signal.type === "offer") {
        // Renegotiation / ICE restart may send a second offer
        if (pc.signalingState === "have-local-offer") {
          await pc.setLocalDescription({ type: "rollback" }).catch(function () {});
        }
        await pc.setRemoteDescription(signal.payload);
        remoteReady = true;
        await flushIce();
        const answer = await pc.createAnswer();
        await pc.setLocalDescription(answer);
        await postSignal("answer", {
          type: pc.localDescription.type,
          sdp: pc.localDescription.sdp,
        });
        setStatus("Answering…");
      } else if (signal.type === "answer") {
        if (pc.signalingState !== "have-local-offer") {
          return;
        }
        await pc.setRemoteDescription(signal.payload);
        remoteReady = true;
        await flushIce();
        setStatus("Connecting…");
      } else if (signal.type === "ice") {
        if (!signal.payload) return;
        if (!remoteReady || !pc.remoteDescription) {
          pendingIce.push(signal.payload);
        } else {
          try {
            await pc.addIceCandidate(signal.payload);
          } catch (err) {
            console.warn("ICE error", err);
          }
        }
      } else if (signal.type === "caption") {
        const text = (signal.payload && signal.payload.text) || "";
        showCaption(text, false);
        if (signal.payload && signal.payload.speak !== false) {
          speakText(text);
        }
      } else if (signal.type === "avatar") {
        const payload = signal.payload || {};
        playAvatarClip(payload.url, payload.keyword || "");
        if (payload.text) showCaption(payload.text, false);
      } else if (signal.type === "hangup") {
        endCall("completed", true, null);
      }
    } catch (err) {
      console.warn("handleSignal error", signal && signal.type, err);
    }
  }

  function hideAvatarStage() {
    if (avatarStage) avatarStage.classList.remove("is-on");
    if (avatarVideo) {
      avatarVideo.pause();
      avatarVideo.removeAttribute("src");
      avatarVideo.load();
    }
    if (avatarLabel) avatarLabel.textContent = "";
  }

  function playAvatarClip(url, keyword) {
    if (!avatarVideo || !url) return;
    if (avatarStage) avatarStage.classList.add("is-on");
    if (avatarLabel) avatarLabel.textContent = keyword || "sign";
    avatarVideo.onended = function () {
      hideAvatarStage();
    };
    avatarVideo.src = url;
    avatarVideo.play().catch(function () {
      /* autoplay may need a prior user gesture */
    });
  }

  async function resolveAndPlayAvatar(text) {
    if (!text || !cfg.avatarResolveUrl || avatarBusy) return;
    avatarBusy = true;
    try {
      const res = await fetch(cfg.avatarResolveUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: text }),
      });
      const data = await res.json();
      if (!data.ok || !data.primary) {
        setStatus(data.error || "No avatar clip for that phrase");
        return;
      }
      const primary = data.primary;
      const now = Date.now();
      if (
        primary.keyword === lastAvatarKeyword &&
        now - lastAvatarAt < 1400
      ) {
        return;
      }
      lastAvatarKeyword = primary.keyword;
      lastAvatarAt = now;
      playAvatarClip(primary.url, primary.keyword);
      showCaption(text, true);
      await postSignal("avatar", {
        keyword: primary.keyword,
        url: primary.url,
        text: text,
      });
    } catch (err) {
      console.warn("avatar resolve failed", err);
    } finally {
      avatarBusy = false;
    }
  }

  function stopAvatarListen() {
    avatarOn = false;
    if (speechRec) {
      try {
        speechRec.onresult = null;
        speechRec.onend = null;
        speechRec.onerror = null;
        speechRec.stop();
      } catch (_) {
        /* ignore */
      }
      speechRec = null;
    }
    if (avatarBtn) {
      avatarBtn.classList.remove("bg-brand-accent/40", "border-brand-accent");
    }
  }

  function startAvatarListen() {
    const SpeechRecognition =
      window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setStatus("Speech recognition not supported — type keywords later");
      return false;
    }
    stopAvatarListen();
    avatarOn = true;
    speechRec = new SpeechRecognition();
    speechRec.continuous = true;
    speechRec.interimResults = false;
    speechRec.lang = "en-US";
    speechRec.onresult = function (event) {
      let chunk = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        if (event.results[i].isFinal) {
          chunk += event.results[i][0].transcript + " ";
        }
      }
      chunk = chunk.trim();
      if (chunk) resolveAndPlayAvatar(chunk);
    };
    speechRec.onerror = function (event) {
      if (event.error === "not-allowed") {
        setStatus("Mic permission needed for speech→avatar");
        stopAvatarListen();
      }
    };
    speechRec.onend = function () {
      if (avatarOn && !ended) {
        try {
          speechRec.start();
        } catch (_) {
          /* restart race */
        }
      }
    };
    try {
      speechRec.start();
      return true;
    } catch (err) {
      console.warn("speech start failed", err);
      stopAvatarListen();
      return false;
    }
  }

  async function poll() {
    if (ended || polling) return;
    polling = true;
    try {
      const res = await fetch(cfg.signalUrl);
      const data = await res.json();
      if (!data.ok) return;
      if (data.status && data.status !== "ongoing") {
        endCall(data.status, true, data.summary || null);
        return;
      }
      for (const signal of data.signals || []) {
        await handleSignal(signal);
      }
    } catch (err) {
      console.warn("poll failed", err);
    } finally {
      polling = false;
    }
  }

  async function startAsCaller() {
    setStatus("Calling…");
    await ensureMedia();
    createPeer();
    localStream.getTracks().forEach(function (track) {
      pc.addTrack(track, localStream);
    });
    const offer = await pc.createOffer({
      offerToReceiveAudio: true,
      offerToReceiveVideo: true,
    });
    await pc.setLocalDescription(offer);
    await postSignal("offer", {
      type: pc.localDescription.type,
      sdp: pc.localDescription.sdp,
    });
    setStatus("Ringing…");
  }

  async function startAsCallee() {
    setStatus("Joining…");
    await ensureMedia();
    createPeer();
    localStream.getTracks().forEach(function (track) {
      pc.addTrack(track, localStream);
    });
    setStatus("Waiting for offer…");
  }

  async function endCall(reason, remote, remoteSummary) {
    if (ended) return;
    ended = true;
    stopTranslateLoop(false);
    stopAvatarListen();
    hideAvatarStage();
    if (tickTimer) clearInterval(tickTimer);
    if (pollTimer) clearInterval(pollTimer);

    if (pc) {
      try {
        pc.close();
      } catch (_) {}
      pc = null;
    }
    if (localStream) {
      localStream.getTracks().forEach(function (t) {
        t.stop();
      });
    }

    let summary = remoteSummary || null;
    if (!remote) {
      try {
        const res = await fetch(cfg.endUrl, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reason: reason || "completed" }),
        });
        const data = await res.json();
        if (data.ok) summary = data.summary;
      } catch (_) {}
    }

    setStatus("Call ended");
    showSummary(summary);
  }

  function showSummary(summary) {
    if (!summaryModal || !summaryBody) {
      window.location.href = cfg.historyUrl;
      return;
    }
    const duration = summary ? summary.duration_minutes : 0;
    const deducted = summary ? summary.minutes_deducted : 0;
    const status = summary ? summary.status : "ended";
    summaryBody.innerHTML =
      '<p class="text-gray-300">Status: <span class="text-white font-medium">' +
      status +
      "</span></p>" +
      '<p class="mt-2 text-gray-300">Duration: <span class="text-white font-medium">' +
      duration +
      " min</span></p>" +
      '<p class="mt-2 text-gray-300">Minutes used: <span class="text-brand-accent font-semibold">' +
      deducted +
      "</span></p>";
    summaryModal.classList.remove("hidden");
    summaryModal.classList.add("flex");
  }

  async function captureAndPredict() {
    if (userRole === "hearing") return;
    if (!translateOn || translateBusy || ended || !localVideo || !cfg.translateUrl) return;
    if (!localVideo.videoWidth || cameraOff) return;
    translateBusy = true;
    try {
      const frameW = localVideo.videoWidth;
      const frameH = localVideo.videoHeight;
      captureCanvas.width = frameW;
      captureCanvas.height = frameH;
      if (handsCanvas) {
        handsCanvas.width = frameW;
        handsCanvas.height = frameH;
      }
      const ctx = captureCanvas.getContext("2d");
      ctx.drawImage(localVideo, 0, 0);
      const blob = await new Promise(function (resolve) {
        captureCanvas.toBlob(resolve, "image/jpeg", 0.72);
      });
      if (!blob) return;

      const form = new FormData();
      form.append("frame", blob, "frame.jpg");
      form.append("model", activeModel || "rf");

      const res = await fetch(cfg.translateUrl, { method: "POST", body: form });
      const data = await res.json();

      if (data.tracking) {
        drawHands(data.tracking, frameW, frameH);
      }

      if (!data.ok) {
        if (data.error) setStatus(data.error);
        return;
      }

      const conf = Number(data.confidence || 0);
      const text = (data.text || "").trim();
      if (!text || conf < confidenceThreshold()) return;

      showCaption(text, true);
      pushTranscript(text);
      speakText(text);

      const now = Date.now();
      if (text !== lastCaptionSent || now - lastCaptionAt > 1600) {
        lastCaptionSent = text;
        lastCaptionAt = now;
        await postSignal("caption", {
          text: text,
          label: data.label,
          model: data.model || activeModel,
          speak: true,
        });
      }
    } catch (err) {
      console.warn("translate failed", err);
    } finally {
      translateBusy = false;
    }
  }

  function startTranslateLoop() {
    if (translateTimer) return;
    translateTimer = setInterval(captureAndPredict, translateIntervalMs());
    captureAndPredict();
  }

  function stopTranslateLoop(keepFlag) {
    if (!keepFlag) translateOn = false;
    if (translateTimer) {
      clearInterval(translateTimer);
      translateTimer = null;
    }
    if (!keepFlag && translateBtn) {
      translateBtn.classList.remove("bg-brand-accent/40", "border-brand-accent");
    }
    if (!keepFlag) {
      showCaption("", true);
      clearHandsOverlay();
      if (transcriptWrap) transcriptWrap.classList.add("hidden");
    }
  }

  if (muteBtn) {
    muteBtn.addEventListener("click", function () {
      if (!localStream) return;
      muted = !muted;
      localStream.getAudioTracks().forEach(function (t) {
        t.enabled = !muted;
      });
      muteBtn.innerHTML = muted
        ? '<i class="fas fa-microphone-slash"></i>'
        : '<i class="fas fa-microphone"></i>';
      muteBtn.classList.toggle("bg-red-500/20", muted);
    });
  }

  if (camBtn) {
    camBtn.addEventListener("click", function () {
      if (!localStream) return;
      cameraOff = !cameraOff;
      localStream.getVideoTracks().forEach(function (t) {
        t.enabled = !cameraOff;
      });
      camBtn.innerHTML = cameraOff
        ? '<i class="fas fa-video-slash"></i>'
        : '<i class="fas fa-video"></i>';
      camBtn.classList.toggle("bg-red-500/20", cameraOff);
      if (cameraOff) clearHandsOverlay();
    });
  }

  if (endBtn) {
    endBtn.addEventListener("click", function () {
      endCall("completed");
    });
  }

  if (translateBtn) {
    translateBtn.addEventListener("click", function () {
      if (userRole === "hearing") return;
      translateOn = !translateOn;
      translateBtn.classList.toggle("bg-brand-accent/40", translateOn);
      translateBtn.classList.toggle("border-brand-accent", translateOn);
      if (translateOn) {
        if (avatarOn) stopAvatarListen();
        setStatus("Sign recognition on · " + activeModel);
        startTranslateLoop();
      } else {
        stopTranslateLoop(false);
        setStatus(connected ? "Connected" : "Connecting…");
      }
    });
  }

  if (avatarBtn) {
    avatarBtn.addEventListener("click", function () {
      if (userRole === "deaf") return;
      if (avatarOn) {
        stopAvatarListen();
        setStatus(connected ? "Connected" : "Connecting…");
        return;
      }
      if (translateOn) stopTranslateLoop(false);
      const ok = startAvatarListen();
      if (!ok) return;
      avatarBtn.classList.add("bg-brand-accent/40", "border-brand-accent");
      setStatus("Speech→avatar on · say keywords (yes, no…)");
    });
  }

  if (modelSelect) {
    modelSelect.addEventListener("change", function () {
      switchModel(modelSelect.value);
    });
  }

  document.addEventListener(
    "click",
    function () {
      unlockRemoteAudio();
    },
    { once: false }
  );

  updateTimerUI();
  loadModels();

  (async function boot() {
    try {
      if (!navigator.mediaDevices || !window.RTCPeerConnection) {
        setStatus("WebRTC not supported in this browser");
        return;
      }
      if (cfg.isCaller) {
        await startAsCaller();
      } else {
        await startAsCallee();
      }
      pollTimer = setInterval(poll, 1000);
      await poll();
    } catch (err) {
      console.error(err);
      setStatus("Camera/mic permission required");
    }
  })();

  window.addEventListener("beforeunload", function () {
    // Only tear down after media connected — don't kill a ringing call on refresh.
    if (!ended && connected) {
      navigator.sendBeacon(
        cfg.endUrl,
        new Blob([JSON.stringify({ reason: "completed" })], {
          type: "application/json",
        })
      );
    }
  });
})();
