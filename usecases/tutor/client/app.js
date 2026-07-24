import { PipecatClient } from "https://esm.run/@pipecat-ai/client-js";
import { SmallWebRTCTransport } from "https://esm.run/@pipecat-ai/small-webrtc-transport";

const $ = (id) => document.getElementById(id);
let client = null;
let connected = false;
let micOn = true;
let camOn = true;
let wakeLock = null;
let level = "A2";
let botLine = null;

document.querySelectorAll(".lvl").forEach((btn) => {
  btn.onclick = () => {
    document.querySelectorAll(".lvl").forEach((b) => b.classList.remove("selected"));
    btn.classList.add("selected");
    level = btn.dataset.level;
  };
});

function setStatus(text, live = false) {
  $("status").textContent = text;
  $("status").classList.toggle("live", live);
}

function addLine(who, text) {
  const el = document.createElement("div");
  el.className = `line ${who}`;
  el.textContent = text;
  $("chat").appendChild(el);
  $("chat").scrollTop = $("chat").scrollHeight;
  return el;
}

async function acquireWakeLock() {
  try { wakeLock = await navigator.wakeLock?.request("screen"); } catch {}
}
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && connected) acquireWakeLock();
});

function attachTrack(track, participant) {
  const isLocal = participant?.local === true;
  if (track.kind === "video" && isLocal) $("preview").srcObject = new MediaStream([track]);
  else if (track.kind === "audio" && !isLocal) $("botAudio").srcObject = new MediaStream([track]);
}

async function connect() {
  setStatus("connecting…");
  $("connectBtn").disabled = true;
  $("connectBtn").textContent = "Connecting…";
  await fetch("/api/level", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ level }),
  });

  client = new PipecatClient({
    transport: new SmallWebRTCTransport(),
    enableMic: true,
    enableCam: true,
    callbacks: {
      onBotStartedSpeaking: () => { $("status").textContent = "Lena spricht"; $("status").classList.add("speaking"); },
      onBotStoppedSpeaking: () => { $("status").textContent = "your turn"; $("status").classList.remove("speaking"); },
      onUserStartedSpeaking: () => { if (connected) $("status").textContent = "listening…"; },
      onTransportStateChanged: (state) => {
        if (state === "ready") {
          connected = true;
          setStatus("in lesson", true);
          $("lvlChip").textContent = level;
          $("lvlChip").hidden = false;
          $("levelPick").style.display = "none";
          $("connectBtn").disabled = false;
          $("connectBtn").textContent = "End";
          $("connectBtn").classList.add("danger");
          $("micBtn").disabled = false;
          $("camBtn").disabled = false;
          $("micBtn").classList.add("on");
          $("camBtn").classList.add("on");
          acquireWakeLock();
          try {
            const local = client?.tracks?.()?.local;
            if (local?.video) $("preview").srcObject = new MediaStream([local.video]);
          } catch {}
        } else if (state === "disconnected" || state === "error") {
          teardown();
        } else {
          setStatus(state);
        }
      },
      onTrackStarted: (track, participant) => attachTrack(track, participant),
      onUserTranscript: (data) => {
        if (data?.final && data?.text) { addLine("user", data.text); botLine = null; }
      },
      onBotTranscript: (data) => {
        if (!data?.text) return;
        if (!botLine) botLine = addLine("bot", "");
        botLine.textContent += data.text;
        $("chat").scrollTop = $("chat").scrollHeight;
      },
      onError: (e) => { console.error("client error", e); setStatus("error"); },
    },
  });
  try {
    await client.connect({ connection_url: "/api/offer" });
  } catch (e) {
    console.error("connect failed", e);
    setStatus("failed");
    client = null;
    $("connectBtn").disabled = false;
    $("connectBtn").textContent = "Start lesson";
  }
}

function teardown() {
  connected = false;
  botLine = null;
  try { wakeLock?.release(); } catch {}
  wakeLock = null;
  $("preview").srcObject = null;
  $("botAudio").srcObject = null;
  setStatus("idle");
  $("status").classList.remove("speaking");
  $("lvlChip").hidden = true;
  $("levelPick").style.display = "block";
  $("connectBtn").disabled = false;
  $("connectBtn").textContent = "Start lesson";
  $("connectBtn").classList.remove("danger");
  $("micBtn").disabled = true;
  $("camBtn").disabled = true;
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

$("camBtn").onclick = () => {
  camOn = !camOn;
  client?.enableCam(camOn);
  $("camBtn").classList.toggle("on", camOn);
};
