"use strict";
// The page: four sections shown in turn. All text from the server or from files goes in with textContent.

const $ = (id) => document.getElementById(id);
const sections = ["form", "plan", "progress", "result"];
let plan = null;      // {job, estimate} after a good check
let timer = null;
let cancelling = false;   // Cancel was clicked and the run has not yet left "running"
const AUDIO_SUFFIXES = [".mp3", ".wav", ".flac", ".m4a", ".ogg"];
const MAX_AUDIO_BYTES = 300 * 1024 * 1024;
const SUFFIX_MESSAGE = "the recording must be .mp3, .wav, .flac, .m4a or .ogg";
const SIZE_MESSAGE = "the recording is too large (300 MiB at most)";

function show(name) {
  for (const s of sections) $(s + "-section").hidden = s !== name;
}

function setError(id, message) {
  $(id).textContent = message || "";
}

async function api(path, body, headers) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: headers || { "Content-Type": "application/json" },
    body: body instanceof Blob ? body : JSON.stringify(body),
  };
  const response = await fetch(path, options);
  let data = {};
  try { data = await response.json(); } catch (e) { /* not JSON */ }
  return { ok: response.ok, status: response.status, data };
}

function plural(n, one, many) {
  return n + " " + (n === 1 ? one : many);
}

function clock(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
}

// ---- 1. your hymn

$("text-file").addEventListener("change", () => {
  const file = $("text-file").files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => { $("text").value = String(reader.result).replace(/^\uFEFF/, ""); };
  reader.onerror = () => setError("form-error", "That text file could not be read.");
  reader.readAsText(file, "UTF-8");
});

$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  setError("form-error", "");
  const file = $("audio").files[0];
  const text = $("text").value;
  if (!file) { setError("form-error", "Choose the recording first."); return; }
  if (!text.trim()) { setError("form-error", "Add the text, by pasting it or choosing a text file."); return; }
  // the server checks these too, but it answers a refused upload while the browser is still sending it
  const name = file.name.toLowerCase();
  if (!AUDIO_SUFFIXES.some((suffix) => name.endsWith(suffix))) { setError("form-error", SUFFIX_MESSAGE); return; }
  if (file.size > MAX_AUDIO_BYTES) { setError("form-error", SIZE_MESSAGE); return; }
  $("check").disabled = true;
  $("check").textContent = "Checking…";
  try {
    const up = await api("/api/audio", file, {
      "Content-Type": "application/octet-stream",
      "X-File-Name": encodeURIComponent(file.name),
    });
    if (!up.ok) { setError("form-error", up.data.error || "The recording could not be uploaded."); return; }
    const checked = await api("/api/check", { upload: up.data.upload, text: text });
    if (!checked.ok) {
      setError("form-error", checked.data.error || "The check failed.");
      if (checked.status === 409) poll();   // a run is going: show it
      return;
    }
    plan = { job: checked.data.job, estimate: checked.data.estimate };
    showPlan();
  } catch (e) {
    setError("form-error", "The app could not be reached. Is it still running?");
  } finally {
    $("check").disabled = false;
    $("check").textContent = "Check";
  }
});

// ---- 2. before it runs

function showPlan() {
  const e = plan.estimate;
  $("plan-summary").textContent = plural(e.lines, "line", "lines") + ". Pronunciation needs "
    + plural(e.pronunciation_calls, "Claude call", "Claude calls") + ".";
  $("run-claude").textContent = "Write with Claude (about " + e.claude_typical + " calls, at most "
    + e.claude_cap + ", on your Claude plan)";
  $("run-rules").textContent = "Write with rules only ("
    + (e.rules_cap > 0 ? plural(e.rules_cap, "Claude call", "Claude calls") : "no Claude calls") + ")";
  setError("plan-error", "");
  show("plan");
}

$("back").addEventListener("click", (event) => { event.preventDefault(); show("form"); });
$("run-claude").addEventListener("click", () => start("claude"));
$("run-rules").addEventListener("click", () => start("baseline"));

async function start(writer) {
  setError("plan-error", "");
  const buttons = [$("run-claude"), $("run-rules")];
  for (const b of buttons) b.disabled = true;
  try {
    const run = await api("/api/run", { job: plan.job, writer: writer });
    if (!run.ok) {
      setError("plan-error", run.data.error || "The run could not start.");
      if (run.status === 409) poll();   // a run is going: show it
      return;
    }
    cancelling = false;
    poll();
  } catch (e) {
    setError("plan-error", "The app could not be reached. Is it still running?");
  } finally {
    for (const b of buttons) b.disabled = false;
  }
}

// ---- 3. progress

const ICONS = { waiting: "○", done: "✓", reused: "✓", failed: "✗" };

function renderSteps(steps, list) {
  list.replaceChildren();
  for (const step of steps) {
    const li = document.createElement("li");
    li.className = step.state;
    const icon = document.createElement("span");
    icon.className = "icon";
    if (step.state === "running") {
      const spin = document.createElement("span");
      spin.className = "spinner";
      icon.appendChild(spin);
    } else {
      icon.textContent = ICONS[step.state] || "○";
    }
    const label = document.createElement("span");
    label.textContent = step.label;
    const parts = [];
    if (step.state === "reused") parts.push("from an earlier run");
    if (step.detail) parts.push(step.detail);
    if (parts.length) {
      const note = document.createElement("span");
      note.className = "small";
      note.textContent = parts.join(" · ");
      label.appendChild(note);
    }
    const time = document.createElement("span");
    time.className = "time";
    if (step.seconds !== null && step.seconds !== undefined && step.state !== "waiting" && step.state !== "reused") {
      time.textContent = clock(step.seconds);
    }
    li.append(icon, label, time);
    list.appendChild(li);
  }
}

function render(status) {
  if (status.state === "idle") { show("form"); return false; }   // the app restarted: start over (typed text stays)
  if (status.state === "running") {
    show("progress");
    renderSteps(status.steps, $("steps"));
    $("elapsed").textContent = clock(status.elapsed_s);
    $("cancel").disabled = cancelling;
    $("cancel").textContent = cancelling ? "Cancelling…" : "Cancel";
    return true;
  }
  cancelling = false;
  $("cancel").textContent = "Cancel";
  renderResult(status);
  return false;
}

async function poll() {
  clearTimeout(timer);
  let status = null;
  try {
    const got = await api("/api/status");
    if (got.ok && got.data && typeof got.data.state === "string") status = got.data;
  } catch (e) { /* unreachable: handled below */ }
  if (status === null) {
    setError("lost", "Lost touch with the app; retrying…");
    timer = setTimeout(poll, 3000);
    return;
  }
  setError("lost", "");
  if (render(status)) timer = setTimeout(poll, 1000);
}

$("cancel").addEventListener("click", async () => {
  cancelling = true;
  $("cancel").disabled = true;
  $("cancel").textContent = "Cancelling…";
  setError("progress-error", "");
  try {
    const result = await api("/api/cancel", {});
    if (!result.ok) {
      cancelling = false;
      setError("progress-error", result.data.error || "Nothing to cancel.");
    }
  } catch (e) {
    cancelling = false;
    setError("progress-error", "The app could not be reached. Is it still running?");
  }
  poll();
});

// ---- 4. result

function renderResult(status) {
  show("result");
  const text = $("result-text"), message = $("result-message"), link = $("review-link");
  const resume = $("resume"), again = $("again");
  link.hidden = resume.hidden = again.hidden = true;
  $("result-steps").replaceChildren();
  $("result-status").textContent = "";
  message.className = "message";
  message.textContent = "";
  setError("result-error", "");
  if (status.state === "done") {
    $("result-heading").textContent = "Done";
    const s = status.summary;
    text.textContent = s
      ? plural(s.lines, "line", "lines") + " written: " + s.passed + " pass the playback check, " + s.flagged
        + " are flagged for review. Claude calls this run: " + s.live_calls + "."
      : "The run finished.";
    $("result-status").textContent = status.string_status || "";
    if (status.review_url) {
      link.href = status.review_url;
      link.hidden = false;
      message.textContent = status.message || "";
    } else {
      message.textContent = status.message || "The review page is not available.";
    }
    again.hidden = false;
  } else if (status.state === "unfinished") {
    $("result-heading").textContent = "Stopped early";
    text.textContent = "The run stopped before it finished. What it did is kept, so you can pick up where it left off.";
    message.textContent = status.message || "";
    offerResume(status);
    stoppedSteps(status);
    again.hidden = false;
  } else if (status.state === "failed") {
    $("result-heading").textContent = "Something went wrong";
    text.textContent = "The run failed.";
    message.className = "message bad";
    message.textContent = status.message || "";
    stoppedSteps(status);
    again.hidden = false;
  } else {
    $("result-heading").textContent = "Cancelled";
    text.textContent = "Cancelled. What it did is kept, so you can pick up where it left off.";
    offerResume(status);
    stoppedSteps(status);
    again.hidden = false;
  }
}

// the Resume button names the most Claude calls it can make
function offerResume(status) {
  const n = status.calls_left;
  const resume = $("resume");
  resume.textContent = "Resume (" + (n > 0 ? "at most " + plural(n, "Claude call", "Claude calls") : "no Claude calls") + ")";
  resume.hidden = typeof n !== "number";
}

// where the run stopped: the step list, read only
function stoppedSteps(status) {
  renderSteps(status.steps || [], $("result-steps"));
}

$("resume").addEventListener("click", async () => {
  setError("result-error", "");
  $("resume").disabled = true;
  try {
    const result = await api("/api/resume", {});
    if (!result.ok) {
      setError("result-error", result.data.error || "The run could not be resumed.");
      if (result.status === 409) poll();
      return;
    }
    cancelling = false;
    poll();
  } catch (e) {
    setError("result-error", "The app could not be reached. Is it still running?");
  } finally {
    $("resume").disabled = false;
  }
});

$("again").addEventListener("click", () => { show("form"); });

// ---- on load: pick up a run that is going or finished

poll().then(() => {
  const visible = sections.some((s) => !$(s + "-section").hidden);
  if (!visible) show("form");
});
