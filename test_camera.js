// Run with node --test test_camera.js. No webcam, network or account required.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const script = readFileSync(__dirname + "/static/app.js", "utf8");
const tick = () => new Promise(resolve => setImmediate(resolve));

async function page(saved = "", devices = ["Phone", "USB webcam"]) {
  const calls = [], requests = [], tracks = [], events = {};
  const fields = {};
  for (const key of ["pause", "preview", "camera-source", "camera-message", "result",
                    "face", "name", "blink", "roll", "mark", "message"]) fields[key] = {};
  const select = fields["camera-source"];
  Object.assign(select, {disabled:true, value:"", replaceChildren() { this.value = ""; }, add() {}});
  Object.assign(fields.preview, {dataset:{frame:"frame", stop:"stop"}, removeAttribute() {},
    videoWidth:640, videoHeight:480, async play() {}});
  const media = {
    addEventListener(name, fn) { events[name] = fn; },
    async enumerateDevices() {
      return devices.map(deviceId => ({kind:"videoinput", deviceId, label:deviceId}));
    },
    async getUserMedia(params) {
      calls.push(params);
      const track = {getSettings:() => ({deviceId:media.actual || params.video.deviceId?.exact}),
                     stop() { this.stopped = true; }};
      tracks.push(track);
      return {getTracks:() => [track], getVideoTracks:() => [track]};
    }
  };
  const doc = {
    querySelector:() => ({}), querySelectorAll:() => [], getElementById:id => fields[id],
    createElement:() => ({getContext:() => ({drawImage() {}}), toBlob:fn => fn(new Blob())}),
    addEventListener:media.addEventListener
  };
  vm.runInNewContext(script, {
    navigator:{mediaDevices:media}, document:doc, window:{addEventListener() {}},
    localStorage:{getItem:() => saved, setItem:(_, value) => { saved = value; }},
    crypto, Option:class {}, Blob, URLSearchParams, setTimeout() {}, AbortSignal,
    fetch:async (url, opts) => {
      requests.push([url, opts.headers["X-Camera-Tab"]]);
      return {ok:true, headers:{get() {}}, json:async () => ({})};
    }
  });
  await tick();
  return {select, media, calls, tracks, requests, events, devices, saved:() => saved, ...fields};
}

test("permission probe stays local, selected webcam is exact and remembered", async () => {
  const p = await page("", []);
  assert.equal(p.calls.length, 0);
  p.devices.push("Phone", "USB webcam");
  await p.pause.onclick();
  assert.ok(p.tracks[0].stopped);
  assert.equal(p.requests.length, 0);
  assert.equal(p.pause.disabled, true);
  p.select.value = "USB webcam";
  p.select.onchange();
  await p.pause.onclick();
  await tick();
  assert.equal(p.calls[1].video.deviceId.exact, "USB webcam");
  assert.equal(p.saved(), "USB webcam");
  assert.equal(p.requests[0][0], "frame");
  p.select.value = "Phone";
  p.select.onchange();
  assert.ok(p.tracks[1].stopped);
  assert.equal(p.requests[1][0], "stop");
  assert.ok(p.mark.disabled);
  await p.pause.onclick();
  await tick();
  assert.notEqual(p.requests[2][1], p.requests[0][1]);
});

test("a missing, substituted or disconnected device never selects a fallback", async () => {
  const p = await page("USB webcam", ["Phone"]);
  assert.equal(p.select.value, "");
  assert.ok(p.pause.disabled);
  p.devices.push("USB webcam");
  await p.events.devicechange();
  assert.equal(p.select.value, "USB webcam");
  p.media.actual = "Phone";
  await p.pause.onclick();
  assert.ok(p.tracks[0].stopped);
  assert.equal(p.requests.length, 0);
  p.media.actual = "USB webcam";
  await p.pause.onclick();
  await tick();
  p.devices.pop();
  await p.events.devicechange();
  assert.ok(p.tracks[1].stopped);
  assert.equal(p.select.value, "");
  assert.ok(p.pause.disabled);
});
