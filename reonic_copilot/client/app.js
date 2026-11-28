import { PipecatClient } from "https://esm.run/@pipecat-ai/client-js";
import { SmallWebRTCTransport } from "https://esm.run/@pipecat-ai/small-webrtc-transport";

const $ = (id) => document.getElementById(id);

let client = null;
let connected = false;
let micOn = true;
let wakeLock = null;
let activeSessionId = null;
let pollTimer = null;
let cameras = [];
let currentCamIndex = 0;

function setStatus(text, live = false) {
  $("status").textContent = text;
  $("status").classList.toggle("live", live);
}

let toastTimeout = null;
function showToast(msg, kind = "ok") {
  const el = $("toast");
  el.textContent = msg;
  el.className = `toast ${kind}`;
  clearTimeout(toastTimeout);
  toastTimeout = setTimeout(() => el.classList.add("hidden"), 3200);
}

function addLine(who, text) {
  const el = document.createElement("div");
  el.className = `line ${who}`;
  el.textContent = text;
  const box = $("transcript");
  box.appendChild(el);
  while (box.children.length > 5) box.removeChild(box.firstChild);
  el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 180 });
}

async function acquireWakeLock() {
  try {
    wakeLock = await navigator.wakeLock?.request("screen");
  } catch {}
}
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && connected) acquireWakeLock();
});

async function refreshCameraListAndPreferRear() {
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    cameras = devices.filter((d) => d.kind === "videoinput");
    if (cameras.length > 1) {
      $("flipBtn").disabled = false;
      // Prefer rear ("back" / "environment") camera on phones for site inspections.
      const rearIdx = cameras.findIndex((c) => /back|rear|environment/i.test(c.label));
      if (rearIdx >= 0 && rearIdx !== currentCamIndex && client?.updateCam) {
        currentCamIndex = rearIdx;
        await client.updateCam(cameras[rearIdx].deviceId);
      }
    }
  } catch {}
}

function attachTrack(track, participant) {
  const isLocal = participant?.local === true;
  if (track.kind === "video" && isLocal) {
    $("preview").srcObject = new MediaStream([track]);
  } else if (track.kind === "audio" && !isLocal) {
    const audio = $("botAudio");
    audio.srcObject = new MediaStream([track]);
    audio.play?.().catch(() => {});
  }
}

async function discoverLatestSessionId() {
  try {
    const res = await fetch("/api/sessions");
    const list = await res.json();
    if (Array.isArray(list) && list.length > 0) {
      activeSessionId = list[0].id;
      $("exportBtn").disabled = false;
      $("sessionMeta").textContent = `Session #${activeSessionId} (${list[0].scope || "reonic"})`;
    }
  } catch {}
}

function renderState(state) {
  if (!state) return;
  const cov = state.coverage || {};
  const photos = state.photos || [];
  const flags = state.flags || [];
  const obs = state.observations || [];

  $("progressText").textContent =
    `${cov.filled_required ?? 0}/${cov.total_required ?? 0} req · ${photos.length} photos`;

  const hb = $("hazardBadge");
  if (flags.length > 0) {
    hb.textContent = `${flags.length} flag${flags.length === 1 ? "" : "s"}`;
    hb.classList.remove("hidden");
  } else {
    hb.classList.add("hidden");
  }

  $("flagsList").innerHTML = flags.length
    ? flags
        .map(
          (f) => `
      <div class="card ${f.severity}">
        <strong>[${f.severity.toUpperCase()}] ${f.title}</strong>
        <div class="muted">${f.kind} — ${f.details}</div>
      </div>`
        )
        .join("")
    : `<p class="muted">None flagged yet.</p>`;

  $("photosGrid").innerHTML = photos.length
    ? photos
        .map(
          (p) => `
      <div class="photo-card">
        <img src="${p.url}" alt="${p.label}">
        <div class="photo-meta">
          <div><strong>${p.slot_id}</strong></div>
          <div class="muted">${p.label}</div>
          <span class="blur-tag ${p.is_blurry ? "blurry" : "sharp"}">
            ${p.is_blurry ? "Blurry — Retake" : `Sharp (${p.sharpness})`}
          </span>
        </div>
      </div>`
        )
        .join("")
    : `<p class="muted">No photos captured yet.</p>`;

  $("obsList").innerHTML = obs.length
    ? obs
        .map(
          (o) => `
      <div class="card">
        <strong>${o.item_id}:</strong> ${o.value}
        <div class="muted">${o.evidence} (${o.confidence})</div>
      </div>`
        )
        .join("")
    : `<p class="muted">No observations logged yet.</p>`;

  const missingAll = [
    ...(cov.missing_photos || []).filter((m) => m.required),
    ...(cov.missing_fields || []).filter((m) => m.required),
  ];
  $("missingList").innerHTML = missingAll.length
    ? missingAll
        .map(
          (m) => `
      <div class="card">
        <strong>${m.label}</strong>
        <div class="muted">${m.item_id}${m.needs_retake_blurry ? " (previous shot blurry)" : ""}</div>
      </div>`
        )
        .join("")
    : `<p class="muted">All required checklist items captured!</p>`;
}

async function pollState() {
  if (!activeSessionId) return;
  try {
    const res = await fetch(`/api/sessions/${activeSessionId}/state`);
    if (res.ok) renderState(await res.json());
  } catch {}
}

function startPolling() {
  stopPolling();
  pollState();
  pollTimer = setInterval(pollState, 2000);
}

function stopPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = null;
}

async function connect() {
  setStatus("connecting…");
  $("connectBtn").disabled = true;
  const mode = $("modeSelect").value;

  client = new PipecatClient({
    transport: new SmallWebRTCTransport(),
    enableMic: true,
    enableCam: true,
    callbacks: {
      onTransportStateChanged: async (state) => {
        if (state === "ready") {
          connected = true;
          setStatus("LIVE", true);
          try {
            const local = client?.tracks?.()?.local;
            if (local?.video) $("preview").srcObject = new MediaStream([local.video]);
          } catch {}
          $("connectBtn").disabled = false;
          $("connectBtn").textContent = "End";
          $("connectBtn").classList.add("danger");
          $("micBtn").disabled = false;
          $("micBtn").classList.add("on");
          $("snapBtn").disabled = false;
          acquireWakeLock();
          await refreshCameraListAndPreferRear();
          await discoverLatestSessionId();
          startPolling();
        } else if (state === "disconnected" || state === "error") {
          teardown();
        } else {
          setStatus(state);
        }
      },
      onTrackStarted: (track, participant) => attachTrack(track, participant),
      onUserTranscript: (data) => {
        if (data?.final && data?.text) addLine("user", data.text);
      },
      onBotTranscript: (data) => {
        if (data?.text) addLine("bot", data.text);
      },
      onError: (e) => {
        console.error("client error", e);
        setStatus("error");
        showToast("Live connection error — use UP button as fallback.", "warn");
      },
    },
  });

  try {
    await client.connect({
      connection_url: "/api/offer",
      requestData: { mode, property_id: "site-visit-001" },
    });
  } catch (e) {
    console.error("connect failed", e);
    setStatus("failed");
    showToast("WebRTC blocked or offline — use UP button to upload photos.", "warn");
    client = null;
    $("connectBtn").disabled = false;
  }
}

function teardown() {
  connected = false;
  stopPolling();
  if (activeSessionId) pollState();
  try { wakeLock?.release(); } catch {}
  wakeLock = null;
  $("preview").srcObject = null;
  $("botAudio").srcObject = null;
  setStatus("idle");
  $("connectBtn").disabled = false;
  $("connectBtn").textContent = "Start";
  $("connectBtn").classList.remove("danger");
  $("micBtn").disabled = true;
  $("flipBtn").disabled = true;
  $("snapBtn").disabled = true;
}

$("connectBtn").onclick = async () => {
  if (connected) {
    try { await client?.disconnect(); } catch {}
    teardown();
    return;
  }
  await connect();
};

$("micBtn").onclick = () => {
  micOn = !micOn;
  client?.enableMic(micOn);
  $("micBtn").classList.toggle("on", micOn);
};

$("flipBtn").onclick = async () => {
  if (cameras.length < 2 || !client?.updateCam) return;
  currentCamIndex = (currentCamIndex + 1) % cameras.length;
  await client.updateCam(cameras[currentCamIndex].deviceId);
  showToast(`Camera: ${cameras[currentCamIndex].label || "switched"}`, "ok");
};

$("snapBtn").onclick = async () => {
  if (!activeSessionId) await discoverLatestSessionId();
  if (!activeSessionId) return;
  try {
    const res = await fetch(`/api/sessions/${activeSessionId}/snap`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slot_id: "unassigned", label: "Manual site snap" }),
    });
    if (!res.ok) {
      showToast("No camera frame available yet.", "warn");
      return;
    }
    const photo = await res.json();
    if (photo.is_blurry) {
      showToast(`Saved, but looks blurry (score ${photo.sharpness}) — hold steady!`, "warn");
    } else {
      showToast(`Crisp evidence photo saved (score ${photo.sharpness})`, "ok");
    }
    pollState();
  } catch {
    showToast("Snap failed.", "warn");
  }
};

$("uploadInput").onchange = async (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  if (!activeSessionId) {
    const res = await fetch("/api/sessions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ property_id: "site-visit-001" }),
    });
    const created = await res.json();
    activeSessionId = created.session_id;
    $("exportBtn").disabled = false;
    $("sessionMeta").textContent = `Session #${activeSessionId} (fallback upload)`;
  }
  const form = new FormData();
  form.append("file", file);
  form.append("slot_id", "unassigned");
  form.append("label", file.name || "Uploaded site photo");
  const up = await fetch(`/api/sessions/${activeSessionId}/upload-photo`, {
    method: "POST",
    body: form,
  });
  if (up.ok) {
    showToast("Photo uploaded to visit evidence!", "ok");
    pollState();
  } else {
    showToast("Upload failed.", "warn");
  }
  e.target.value = "";
};

$("drawerBtn").onclick = () => {
  $("drawer").classList.remove("hidden");
  pollState();
};
$("closeDrawerBtn").onclick = () => $("drawer").classList.add("hidden");

$("exportBtn").onclick = async () => {
  if (!activeSessionId) return;
  $("exportBtn").disabled = true;
  $("exportBtn").textContent = "Synthesizing with Gemini…";
  try {
    const res = await fetch(`/api/sessions/${activeSessionId}/bundle?synthesize=true`);
    const bundle = await res.json();
    await navigator.clipboard?.writeText(JSON.stringify(bundle, null, 2));
    showToast("Reonic Visit Bundle copied to clipboard!", "ok");
  } catch {
    showToast("Export failed.", "warn");
  } finally {
    $("exportBtn").disabled = false;
    $("exportBtn").textContent = "Synthesize & Copy Reonic Bundle";
  }
};
