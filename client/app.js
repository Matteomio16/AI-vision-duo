import { PipecatClient } from "https://esm.run/@pipecat-ai/client-js";
import { SmallWebRTCTransport } from "https://esm.run/@pipecat-ai/small-webrtc-transport";

const $ = (id) => document.getElementById(id);
let client = null;
let connected = false;
let micOn = true;
let camOn = true;
let wakeLock = null;

function setStatus(text, live = false) {
  $("status").textContent = text;
  $("status").classList.toggle("live", live);
}

function addLine(who, text) {
  const el = document.createElement("div");
  el.className = `line ${who}`;
  el.textContent = text;
  const box = $("transcript");
  box.appendChild(el);
  while (box.children.length > 6) box.removeChild(box.firstChild);
  el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200 });
}

async function acquireWakeLock() {
  try {
    wakeLock = await navigator.wakeLock?.request("screen");
  } catch {}
}
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && connected) acquireWakeLock();
});

function attachTrack(track, participant) {
  const isLocal = participant?.local === true;
  if (track.kind === "video" && isLocal) {
    $("preview").srcObject = new MediaStream([track]);
  } else if (track.kind === "audio" && !isLocal) {
    $("botAudio").srcObject = new MediaStream([track]);
  }
}

async function connect() {
  setStatus("connecting…");
  $("connectBtn").disabled = true;
  client = new PipecatClient({
    transport: new SmallWebRTCTransport(),
    enableMic: true,
    enableCam: true,
    callbacks: {
      onTransportStateChanged: (state) => {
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
          $("camBtn").disabled = false;
          $("micBtn").classList.add("on");
          $("camBtn").classList.add("on");
          acquireWakeLock();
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
      },
    },
  });
  try {
    await client.connect({ connection_url: "/api/offer" });
  } catch (e) {
    console.error("connect failed", e);
    setStatus("failed");
    client = null;
    $("connectBtn").disabled = false;
  }
}

function teardown() {
  connected = false;
  try { wakeLock?.release(); } catch {}
  wakeLock = null;
  $("preview").srcObject = null;
  $("botAudio").srcObject = null;
  setStatus("idle");
  $("connectBtn").disabled = false;
  $("connectBtn").textContent = "Start";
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
