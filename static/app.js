"use strict";
const byId = id => document.getElementById(id);
const csrf = document.querySelector('meta[name="csrf-token"]').content;
let cameraTab = document.querySelector("video#preview") ? crypto.randomUUID() : null;

async function request(url, form = null, timeout = 8000) {
  const options = { signal: AbortSignal.timeout(timeout) };
  if (form) {
    options.method = "POST";
    options.headers = { "X-CSRF-Token": csrf };
    if (cameraTab) options.headers["X-Camera-Tab"] = cameraTab;
    options.body = form instanceof Blob ? form : new URLSearchParams(form);
  }
  const response = await fetch(url, options);
  if (response.status === 401 || response.status === 403) {
    location.replace("/login");
    throw new Error("Session expired.");
  }
  if (response.headers.get("Content-Type")?.startsWith("image/jpeg")) return response.blob();
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || "Could not complete request.");
  return data;
}

document.querySelectorAll(".dismiss").forEach(button => {
  button.onclick = () => button.parentElement.remove();
});
document.querySelectorAll(".reveal").forEach(button => {
  button.onclick = () => {
    const input = byId(button.getAttribute("aria-controls"));
    const visible = input.type === "password";
    input.type = visible ? "text" : "password";
    button.setAttribute("aria-pressed", String(visible));
  };
});
document.querySelectorAll("[data-delete]").forEach(form => {
  form.onsubmit = () => confirm("Permanently delete " + form.dataset.delete +
    ", their face samples and all their attendance records? This cannot be undone.");
});
document.querySelectorAll("[data-clear]").forEach(form => {
  form.onsubmit = () => confirm("Permanently remove face enrollment for " + form.dataset.clear +
    "? The student and attendance records will be kept.");
});
document.querySelectorAll(".mark").forEach(button => {
  button.onclick = async () => {
    if (!confirm("Manually mark " + button.dataset.name + " present today under your account?")) return;
    button.disabled = true;
    try {
      await request(button.dataset.url, {});
      location.reload();
    } catch (error) {
      alert(error.message);
      button.disabled = false;
    }
  };
});

function dashboard() {
  function entry(row) {
    const item = document.createElement("li");
    const avatar = document.createElement("span");
    avatar.className = "avatar";
    avatar.textContent = row.name[0].toUpperCase();
    const name = document.createElement("div");
    name.textContent = row.name;
    const roll = document.createElement("small");
    roll.textContent = row.roll;
    name.append(roll);
    const time = document.createElement("time");
    time.textContent = row.time;
    item.append(avatar, name, time);
    return item;
  }
  async function update() {
    try {
      if (document.hidden) return;
      const stats = await request("/api/dashboard-stats");
      if (stats.today !== byId("today").textContent) return location.reload();
      for (const key of ["total_students", "present_today", "remaining", "total_sessions"]) {
        byId(key).textContent = stats[key];
      }
      byId("attendance_rate").textContent = stats.attendance_rate + "%";
      document.querySelectorAll(".chart a").forEach((link, index) => {
        const meter = link.querySelector("meter");
        meter.max = Math.max(stats.total_students, 1);
        meter.value = stats.week[index].count;
        link.querySelector("strong").textContent = meter.value;
      });
      byId("recent").replaceChildren(...stats.recent.map(entry));
      byId("empty").hidden = stats.recent.length > 0;
      byId("refresh-error").hidden = true;
    } catch {
      byId("refresh-error").hidden = false;
    } finally {
      setTimeout(update, 6000);
    }
  }
  update();
}

function camera() {
  const preview = byId("preview"), pause = byId("pause"), result = byId("result");
  const capture = byId("capture"), train = byId("train"), mark = byId("mark");
  const expectedRoll = byId("expected-roll");
  const canvas = document.createElement("canvas");
  let paused = Boolean(cameraTab), connected = false, busy = false, version = 0;
  let candidate = null, objectUrl = null, audio;
  const active = () => !paused && !document.hidden;

  function controls() {
    if (capture) {
      capture.disabled = busy || !connected;
      train.disabled = busy || !byId("progress").value;
    } else {
      mark.disabled = busy || !connected || !candidate || !expectedRoll?.value.trim();
    }
  }

  function clear(message) {
    candidate = null;
    connected = false;
    preview.hidden = true;
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = null;
    preview.removeAttribute("src");
    byId("camera-message").hidden = false;
    byId("camera-message").textContent = message;
    if (capture && cameraTab) byId("face-guide").textContent = "";
    if (mark) {
      byId("face").textContent = "—";
      byId("name").textContent = "Waiting for camera";
      byId("roll").textContent = "";
      byId("blink").textContent = "Waiting";
      byId("message").textContent = message;
      result.hidden = true;
    }
    controls();
  }

  function toggle() {
    version++;
    pause.textContent = paused ? "Resume camera" : "Pause camera";
    clear(active() ? "Starting camera…" : "Camera paused");
  }
  const source = byId("camera-source");
  const preference = "attendance.webcam";
  let preferred = "", opening = false, listing = 0;

  function resetButton() {
    opening = false;
    pause.textContent = source.disabled ? "Show cameras" : "Start camera";
    pause.disabled = !source.disabled && !source.value;
  }

  function stopBrowser(message = "Camera paused") {
    const sharing = !paused;
    paused = true;
    version++;
    listing++;
    preview.srcObject?.getTracks().forEach(track => track.stop());
    preview.srcObject = null;
    resetButton();
    clear(message);
    if (sharing) request(preview.dataset.stop, {}).catch(() => {});
  }

  function cameraError(error) {
    switch (error.name) {
      case "NotAllowedError":
        return "Camera access blocked. Allow Camera in this site's browser permissions, then try again.";
      case "NotFoundError":
      case "OverconstrainedError":
        return "Selected webcam unavailable. Reconnect it or choose another camera.";
      case "NotReadableError":
      case "AbortError":
        return "Cannot open the webcam. Close other camera apps or choose another camera.";
      default:
        return "Camera unavailable. Check device permissions and try again.";
    }
  }

  // Permission may be required to see camera names. Never upload the probe.
  async function listCameras(ask = false) {
    const current = ++listing;
    let probe;
    if (ask) {
      opening = true;
      pause.disabled = true;
      clear("Allow camera access to list your webcams.");
    }
    try {
      if (ask) probe = await navigator.mediaDevices.getUserMedia({video:true, audio:false});
      const devices = (await navigator.mediaDevices.enumerateDevices())
        .filter(device => device.kind === "videoinput" && device.deviceId);
      if (current !== listing || document.hidden) return;
      const choice = source.value || preferred;
      const available = devices.some(device => device.deviceId === choice);
      if (!paused && !available) stopBrowser("Camera disconnected.");
      source.replaceChildren(new Option(devices.length ? "Choose a webcam" : "Allow access to list webcams", ""));
      devices.forEach((device, i) => source.add(new Option(device.label || "Camera " + (i+1), device.deviceId)));
      source.disabled = !devices.length;
      if (available) source.value = choice;
      if (!paused) return;
      if (!devices.length) clear(ask ? "No webcam found. Connect one and try again." : "Select Show cameras and allow camera access.");
      else if (available) clear("Select Start camera to use the selected webcam.");
      else clear(choice ? "Previous webcam unavailable. Choose a camera to continue." : "Choose your webcam above, then select Start camera.");
      resetButton();
    } catch (error) {
      if (current === listing && paused) {
        clear(cameraError(error));
        resetButton();
      }
    } finally {
      probe?.getTracks().forEach(track => track.stop());
    }
  }

  async function startBrowser() {
    const id = source.value;
    if (source.disabled || !id) return listCameras(true);
    listing++;
    const current = ++version;
    opening = true;
    pause.disabled = true;
    clear("Opening the selected webcam.");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {deviceId:{exact:id}, width:{ideal:640}, height:{ideal:480}}, audio:false
      });
      const track = stream.getVideoTracks()[0];
      const actual = track?.getSettings().deviceId;
      if (document.hidden || current !== version || !track || (actual && actual !== id)) {
        stream.getTracks().forEach(t => t.stop());
        if (current === version) stopBrowser("Selected webcam unavailable. Choose another camera.");
        return;
      }
      track.onended = () => {
        if (current === version) stopBrowser("Camera disconnected. Reconnect it or choose another camera.");
      };
      preview.srcObject = stream;
      await preview.play();
      if (current !== version) return;
      // Do not carry over blink or capture state from the previous webcam.
      cameraTab = crypto.randomUUID();
      preferred = id;
      try { localStorage.setItem(preference, id); } catch { /* Storage disabled */ }
      paused = opening = false;
      pause.disabled = false;
      pause.textContent = "Pause camera";
      preview.hidden = false;
      byId("camera-message").hidden = true;
      upload(current);
    } catch (error) {
      if (current === version) stopBrowser(cameraError(error));
    }
  }

  async function upload(current) {
    if (!active() || current !== version) return;
    try {
      const ratio = Math.min(1, 640 / Math.max(preview.videoWidth, preview.videoHeight));
      canvas.width = Math.round(preview.videoWidth * ratio);
      canvas.height = Math.round(preview.videoHeight * ratio);
      canvas.getContext("2d").drawImage(preview, 0, 0, canvas.width, canvas.height);
      const jpeg = await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", .82));
      if (!active() || current !== version) return;
      if (!jpeg) throw new Error("Camera encoding failed.");
      const data = await request(preview.dataset.frame, jpeg, 4500);
      if (!active() || current !== version) return;
      connected = capture ? data.face_found : true;
      if (mark && !busy) showStatus(data);
      if (capture) byId("face-guide").textContent = connected ? "One face in view" : "Center one face to enable capture.";
      controls();
      setTimeout(() => upload(current), 65);
    } catch {
      if (current === version) stopBrowser("Camera connection interrupted. Start the camera to reconnect.");
    }
  }

  async function frames() {
    const current = version;
    try {
      if (!active()) return;
      const frame = await request(preview.dataset.feed, null, 2500);
      if (current !== version) return;
      if (!(frame instanceof Blob)) return clear(frame.message);
      const oldUrl = objectUrl;
      objectUrl = URL.createObjectURL(frame);
      preview.src = objectUrl;
      preview.hidden = false;
      if (oldUrl) URL.revokeObjectURL(oldUrl);
      byId("camera-message").hidden = true;
      connected = true;
      controls();
    } catch {
      if (current === version) clear("Feed interrupted. Reconnecting…");
    } finally {
      setTimeout(frames, connected ? 105 : 450);
    }
  }

  function notify(message, success) {
    result.className = "notice " + (success ? "success" : "error");
    result.textContent = message;
    result.hidden = false;
  }

  async function enroll(button) {
    if (busy) return;
    busy = true;
    controls();
    result.className = "notice";
    result.textContent = button === train ? "Training the model…" : "Capturing…";
    try {
      const data = await request(button.dataset.url, {}, 90000);
      if (button === capture) {
        byId("progress").value = data.sample_count;
        byId("count").textContent = data.sample_count + " saved";
      }
      notify(data.message, true);
    } catch (error) {
      notify(error.message, false);
    } finally {
      busy = false;
      controls();
    }
  }

  function chime() {
    if (!byId("sound").checked || !window.AudioContext) return;
    audio ??= new AudioContext();
    const oscillator = audio.createOscillator(), volume = audio.createGain();
    oscillator.frequency.value = 740;
    volume.gain.value = .12;
    volume.gain.exponentialRampToValueAtTime(.001, audio.currentTime + .35);
    oscillator.connect(volume).connect(audio.destination);
    oscillator.start();
    oscillator.stop(audio.currentTime + .36);
  }

  async function submit() {
    if (!candidate || busy || !active() || !expectedRoll?.value.trim()) return;
    // Keep the preview running. A modal would freeze frame uploads while the match expires.
    busy = true;
    controls();
    const current = version;
    try {
      const data = await request("/api/live-mark", {student_id: candidate, roll_no: expectedRoll.value});
      if (current !== version) return;
      notify(data.message, true);
      expectedRoll.value = "";
      if (!data.already_marked) chime();
    } catch (error) {
      if (current === version) notify(error.message, false);
    } finally {
      busy = false;
      candidate = null;
      controls();
    }
  }

  function showStatus(data) {
      byId("name").textContent = data.name || (data.face_found ? "No match" : "Looking for a face…");
      byId("roll").textContent = data.student_id ? "Suggested match" : "";
      byId("face").textContent = data.face_found ? "Yes" : "No";
      byId("blink").textContent = data.live ? "Passed" : "Waiting";
      byId("message").textContent = data.marked_today ? "Already present today." : data.message;
      candidate = data.live && !data.marked_today ? data.student_id : null;
      controls();
  }

  async function status() {
    const current = version;
    try {
      if (!connected || busy || !active()) return;
      const data = await request("/api/live-status", null, 2500);
      if (!connected || busy || current !== version) return;
      showStatus(data);
    } catch {
      if (current === version) clear("Status unavailable. Reconnecting…");
    } finally {
      setTimeout(status, 500);
    }
  }
  if (capture) {
    capture.onclick = () => enroll(capture);
    train.onclick = () => enroll(train);
  } else {
    mark.onclick = submit;
    expectedRoll?.addEventListener("input", controls);
    if (!cameraTab) status();
  }
  if (cameraTab) {
    const media = navigator.mediaDevices;
    if (!media?.getUserMedia || !media.enumerateDevices) {
      pause.disabled = true;
      return clear("Camera access needs HTTPS and a supported browser.");
    }
    try { preferred = localStorage.getItem(preference) || ""; } catch { /* Storage disabled */ }
    source.onchange = () => stopBrowser(source.value ? "Select Start camera to use the selected webcam." : "Choose your webcam above.");
    pause.onclick = () => paused ? startBrowser() : stopBrowser();
    media.addEventListener?.("devicechange", () => {
      if (!document.hidden && !opening) return listCameras();
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) stopBrowser();
      else listCameras();
    });
    window.addEventListener("pagehide", () => stopBrowser());
    listCameras();
  } else {
    pause.onclick = () => { paused = !paused; toggle(); };
    document.addEventListener("visibilitychange", toggle);
    frames();
  }
}

if (byId("today")) dashboard();
if (byId("preview")) camera();
if (byId("portrait")) drawPortrait(byId("portrait"));

// Project a curved facial surface onto a static, decorative measurement grid.
function drawPortrait(canvas) {
  const ctx = canvas.getContext("2d");
  ctx.translate(530,450);
  const line = (x,y,u,v) => { ctx.beginPath(); ctx.moveTo(x,y); ctx.lineTo(u,v); ctx.stroke(); };
  ctx.strokeStyle = "#73ded83b";
  ctx.lineWidth = 1.5;
  for (const radius of [360,378]) {
    ctx.beginPath(); ctx.arc(0,0,radius,0,Math.PI*2); ctx.stroke();
  }
  for (let i=0; i<120; i++) {
    ctx.rotate(Math.PI/60);
    line(0,378,0,i%5 ? 386 : 398);
  }
  ctx.strokeStyle = "#6eeed3";
  ctx.lineWidth = 4;
  for (const x of [-1,1]) for (const y of [-1,1]) {
    line(x*292,y*316,x*292,y*263);
    line(x*292,y*316,x*239,y*316);
  }
  const bump = (x,y,w,h) => Math.exp(-(x*x/(w*w) + y*y/(h*h)));
  function point(a,b) {
    const v = Math.sin(b), u = Math.sin(a) * Math.cos(b) * (1 - .23*Math.max(v,0));
    const x = Math.abs(u);
    const eye = bump(x-.37,v+.12,.22,.079);
    const lip = bump(x,v-.48+.065*x,.27,.027);
    const nose = bump(x,v-.12,.135,.29);
    const brow = bump(x-.38,v+.249-.18*(x-.35),.28,.066);
    const z = 202*Math.cos(a)*Math.cos(b) + 66*nose + 36*bump(x,v-.21,.145,.091)
      - 27*eye + 18*brow + 19*bump(x-.46,v-.087,.23,.16)
      + 29*bump(x,v-.48,.25,.10) - 19*lip + 24*bump(x,v-.73,.29,.13);
    return [u*226+.44*z-32, v*300+.078*z-15, 1-.85*eye-.9*lip+.5*nose+.6*brow];
  }
  for (let j=-55; j<=55; j++) {
    for (let i=-50;i<=50;i++) {
      const a = i*.031, b = j*.0275;
      const [x,y,shade] = point(a,b);
      const alpha = Math.min(1,Math.max(.06,shade*(.62+.24*Math.sin(a+1)+.1*Math.cos(b*7))));
      const color = 'rgba('+Math.round(110-36*b)+','+Math.round(216+24*a)+',226,';
      ctx.strokeStyle = color + alpha*.42 + ')';
      ctx.lineWidth = 1;
      if (i<50) line(x,y,...point(a+.031,b));
      if (j<55) line(x,y,...point(a,b+.0275));
      ctx.fillStyle = color + alpha + ')';
      ctx.beginPath(); ctx.arc(x,y,1.65*alpha+.34,0,Math.PI*2); ctx.fill();
    }
  }
  const glow = ctx.createLinearGradient(-335,0,335,0);
  glow.addColorStop(0,"#5ce5c200"); glow.addColorStop(.5,"#a2ffeb"); glow.addColorStop(1,"#5ce5c200");
  ctx.strokeStyle = glow;
  ctx.lineWidth = 3;
  ctx.shadowColor = "#45ffcb"; ctx.shadowBlur = 18;
  line(-335,39,335,39);
}
