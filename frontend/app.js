const params = new URLSearchParams(window.location.search);
let currentPatientId = params.get("patient_id") || "patient-demo-01";
const SPEECH_LANG_MAP = {
  en: "en-IN",
  hi: "hi-IN",
  ta: "ta-IN",
  mr: "mr-IN",
  bn: "bn-IN",
};

const els = {
  modeBadge: document.getElementById("modeBadge"),
  languageSelect: document.getElementById("languageSelect"),
  patientBadge: document.getElementById("patientBadge"),
  patientInput: document.getElementById("patientInput"),
  switchPatientBtn: document.getElementById("switchPatientBtn"),
  copyQrLinkBtn: document.getElementById("copyQrLinkBtn"),
  qrLinkStatus: document.getElementById("qrLinkStatus"),
  auditList: document.getElementById("auditList"),
  uploadForm: document.getElementById("uploadForm"),
  fileInput: document.getElementById("fileInput"),
  selectedFileName: document.getElementById("selectedFileName"),
  docTypeSelect: document.getElementById("docTypeSelect"),
  notesInput: document.getElementById("notesInput"),
  uploadStatus: document.getElementById("uploadStatus"),
  documentList: document.getElementById("documentList"),
  micBtn: document.getElementById("micBtn"),
  micLabel: document.getElementById("micLabel"),
  voiceHint: document.getElementById("voiceHint"),
  askForm: document.getElementById("askForm"),
  questionInput: document.getElementById("questionInput"),
  answerCard: document.getElementById("answerCard"),
  safetyBadge: document.getElementById("safetyBadge"),
  supportScore: document.getElementById("supportScore"),
  transcriptText: document.getElementById("transcriptText"),
  answerText: document.getElementById("answerText"),
  flaggedBanner: document.getElementById("flaggedBanner"),
  citationsList: document.getElementById("citationsList"),
  disclaimerText: document.getElementById("disclaimerText"),
  speakAgainBtn: document.getElementById("speakAgainBtn"),
};

let lastAudioPayload = null;
let lastAnswerText = "";
let isRecording = false;
let mediaStream = null;
let audioCtx = null;
let scriptProcessor = null;
let recordedSamples = [];
let recognition = null;
let liveTranscript = "";

async function init() {
  const initialLang = params.get("lang");
  if (initialLang && SPEECH_LANG_MAP[initialLang]) {
    els.languageSelect.value = initialLang;
  }
  syncPatientUI();
  await loadHealth();
  await loadDocuments();
  await loadAuditLogs();
}

function syncPatientUI() {
  els.patientBadge.textContent = currentPatientId;
  els.patientInput.value = currentPatientId;
}

els.switchPatientBtn.addEventListener("click", async () => {
  const nextId = els.patientInput.value.trim();
  if (!nextId) return;
  currentPatientId = nextId;
  syncPatientUI();
  els.answerCard.classList.add("hidden");
  await loadDocuments();
  await loadAuditLogs();
});

els.copyQrLinkBtn.addEventListener("click", async () => {
  const url = `${window.location.origin}/?patient_id=${encodeURIComponent(currentPatientId)}&lang=${encodeURIComponent(els.languageSelect.value)}`;
  try {
    await navigator.clipboard.writeText(url);
    els.qrLinkStatus.textContent = `Copied QR onboarding link for ${currentPatientId}`;
  } catch {
    els.qrLinkStatus.textContent = url;
  }
});

async function loadHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    els.modeBadge.textContent =
      data.mode === "gcp" ? "LIVE GCP CREDITS" : "LOCAL DEMO MODE";
  } catch {
    els.modeBadge.textContent = "OFFLINE";
  }
}

async function loadDocuments() {
  const res = await fetch(`/api/documents?patient_id=${encodeURIComponent(currentPatientId)}`);
  const docs = await res.json();
  els.documentList.innerHTML = "";
  if (!docs.length) {
    els.documentList.innerHTML = "<li class='helper'>No documents indexed for this patient ID yet.</li>";
    return;
  }
  for (const doc of docs) {
    const li = document.createElement("li");
    li.className = "doc-item";
    li.innerHTML = `
      <div class="doc-title">
        <span>${escapeHtml(doc.filename)}</span>
        <span class="pill">${escapeHtml(doc.doc_type)}</span>
      </div>
      <div class="doc-meta">${escapeHtml(doc.extracted_preview)}</div>
    `;
    els.documentList.appendChild(li);
  }
}

async function loadAuditLogs() {
  const res = await fetch(`/api/audit?patient_id=${encodeURIComponent(currentPatientId)}&limit=8`);
  const logs = await res.json();
  els.auditList.innerHTML = "";
  if (!logs.length) {
    els.auditList.innerHTML = "<li class='helper'>No questions asked yet for this patient.</li>";
    return;
  }
  for (const item of logs) {
    const li = document.createElement("li");
    li.className = "audit-item";
    const pct = Math.round((item.support_score || 0) * 100);
    li.innerHTML = `
      <div class="audit-row">
        <span>${escapeHtml(item.question)}</span>
        <span class="pill">${escapeHtml(item.safety_status)} (${pct}%)</span>
      </div>
      <div class="doc-meta">Channel: ${escapeHtml(item.channel)} • Lang: ${escapeHtml(item.language)} • Citations: ${item.citation_count}</div>
    `;
    els.auditList.appendChild(li);
  }
}

els.fileInput.addEventListener("change", () => {
  const file = els.fileInput.files?.[0];
  els.selectedFileName.textContent = file ? file.name : "Supports JPG, PNG, PDF, TXT";
});

els.uploadForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const file = els.fileInput.files?.[0];
  if (!file) return;

  els.uploadStatus.textContent = "Uploading and indexing...";
  const form = new FormData();
  form.append("file", file);
  form.append("patient_id", currentPatientId);
  form.append("doc_type", els.docTypeSelect.value);
  form.append("notes", els.notesInput.value.trim());

  try {
    const res = await fetch("/api/documents/upload", { method: "POST", body: form });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Upload failed");
    els.uploadStatus.textContent = `Indexed ${data.chunks_indexed} section(s) (${data.mode.toUpperCase()}).`;
    els.uploadForm.reset();
    els.selectedFileName.textContent = "Supports JPG, PNG, PDF, TXT";
    await loadDocuments();
  } catch (err) {
    els.uploadStatus.textContent = `Error: ${err.message}`;
  }
});

els.askForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = els.questionInput.value.trim();
  if (!q) return;
  await askTextQuestion(q, els.languageSelect.value);
});

document.querySelectorAll(".chip").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const q = btn.getAttribute("data-q");
    const lang = btn.getAttribute("data-lang") || "en";
    els.languageSelect.value = lang;
    els.questionInput.value = q;
    await askTextQuestion(q, lang);
  });
});

async function askTextQuestion(question, language) {
  els.voiceHint.textContent = "Checking your records & verifying grounding...";
  const res = await fetch("/api/ask/text", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ patient_id: currentPatientId, question, language }),
  });
  const data = await res.json();
  renderAnswer(data);
  speakResponse(data);
}

els.micBtn.addEventListener("click", async () => {
  if (!isRecording) {
    await startVoiceRecording();
  } else {
    await stopVoiceRecording();
  }
});

async function startVoiceRecording() {
  liveTranscript = "";
  recordedSamples = [];
  isRecording = true;
  els.micBtn.classList.add("recording");
  els.micBtn.setAttribute("aria-pressed", "true");
  els.micLabel.textContent = "Listening... Tap to Stop";
  els.voiceHint.textContent = "Speak clearly into your microphone.";

  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (SpeechRec) {
    recognition = new SpeechRec();
    recognition.lang = SPEECH_LANG_MAP[els.languageSelect.value] || "en-IN";
    recognition.interimResults = true;
    recognition.continuous = true;
    recognition.onresult = (event) => {
      let text = "";
      for (let i = 0; i < event.results.length; i++) {
        text += event.results[i][0].transcript + " ";
      }
      liveTranscript = text.trim();
      els.voiceHint.textContent = liveTranscript || "Listening...";
    };
    try {
      recognition.start();
    } catch {
      // Ignore if browser restricts concurrent recognition
    }
  }

  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    audioCtx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
    const source = audioCtx.createMediaStreamSource(mediaStream);
    scriptProcessor = audioCtx.createScriptProcessor(4096, 1, 1);
    scriptProcessor.onaudioprocess = (e) => {
      if (isRecording) {
        recordedSamples.push(new Float32Array(e.inputBuffer.getChannelData(0)));
      }
    };
    source.connect(scriptProcessor);
    scriptProcessor.connect(audioCtx.destination);
  } catch {
    els.voiceHint.textContent = "Microphone access denied. You can still type below.";
  }
}

async function stopVoiceRecording() {
  isRecording = false;
  els.micBtn.classList.remove("recording");
  els.micBtn.setAttribute("aria-pressed", "false");
  els.micLabel.textContent = "Tap to Speak";

  if (recognition) {
    try {
      recognition.stop();
    } catch {}
    recognition = null;
  }
  if (scriptProcessor) {
    scriptProcessor.disconnect();
    scriptProcessor = null;
  }
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => t.stop());
    mediaStream = null;
  }
  let sampleRate = 16000;
  if (audioCtx) {
    sampleRate = audioCtx.sampleRate;
    await audioCtx.close();
    audioCtx = null;
  }

  const wavBlob = encodeWav(recordedSamples, sampleRate);
  const form = new FormData();
  form.append("patient_id", currentPatientId);
  form.append("language", els.languageSelect.value);
  form.append("transcript_hint", liveTranscript || els.questionInput.value.trim());
  if (wavBlob) {
    form.append("audio", wavBlob, "question.wav");
  }

  els.voiceHint.textContent = "Verifying answer with Discovery Engine...";
  const res = await fetch("/api/ask/voice", { method: "POST", body: form });
  const data = await res.json();
  if (!res.ok) {
    els.voiceHint.textContent = data.detail || "Could not process voice input.";
    return;
  }
  els.voiceHint.textContent = "Speak in English, Hindi, Tamil, Marathi, or Bengali.";
  renderAnswer(data);
  speakResponse(data);
}

function renderAnswer(data) {
  els.answerCard.classList.remove("hidden");
  els.transcriptText.textContent = data.question_transcript;
  els.answerText.textContent = data.answer_text;
  els.disclaimerText.textContent = data.disclaimer;

  const pct = Math.round((data.grounding.support_score || 0) * 100);
  els.supportScore.textContent = `${pct}%`;

  els.safetyBadge.className = "safety-badge";
  if (data.grounding.safety_status === "VERIFIED") {
    els.safetyBadge.classList.add("badge-verified");
    els.safetyBadge.textContent = "VERIFIED IN DOCS";
  } else if (data.grounding.safety_status === "PARTIAL_MATCH") {
    els.safetyBadge.classList.add("badge-partial");
    els.safetyBadge.textContent = "PARTIAL MATCH";
  } else {
    els.safetyBadge.classList.add("badge-review");
    els.safetyBadge.textContent = "NEEDS DOCTOR REVIEW";
  }

  if (data.grounding.flagged_reason) {
    els.flaggedBanner.classList.remove("hidden");
    els.flaggedBanner.textContent = data.grounding.flagged_reason;
  } else {
    els.flaggedBanner.classList.add("hidden");
  }

  els.citationsList.innerHTML = "";
  if (!data.grounding.citations.length) {
    els.citationsList.innerHTML = "<div class='helper'>No matching document citations found.</div>";
  } else {
    for (const cite of data.grounding.citations) {
      const div = document.createElement("div");
      div.className = "citation-card";
      div.innerHTML = `
        <div class="citation-title">${escapeHtml(cite.title)}</div>
        <div>${escapeHtml(cite.snippet)}</div>
      `;
      els.citationsList.appendChild(div);
    }
  }
  loadAuditLogs();
}

function speakResponse(data) {
  lastAudioPayload = data.audio_base64
    ? `data:${data.audio_mime_type || "audio/wav"};base64,${data.audio_base64}`
    : null;
  lastAnswerText = data.answer_text;

  if (lastAudioPayload) {
    const audio = new Audio(lastAudioPayload);
    audio.play().catch(() => speakViaBrowser(data.answer_text, data.language));
    return;
  }
  if (data.use_browser_tts) {
    speakViaBrowser(data.answer_text, data.language);
  }
}

function speakViaBrowser(text, language) {
  if (!("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
  const utter = new SpeechSynthesisUtterance(text);
  utter.lang = SPEECH_LANG_MAP[language] || "en-IN";
  utter.rate = 0.95;
  window.speechSynthesis.speak(utter);
}

els.speakAgainBtn.addEventListener("click", () => {
  if (lastAudioPayload) {
    new Audio(lastAudioPayload).play().catch(() => {});
  } else if (lastAnswerText) {
    speakViaBrowser(lastAnswerText, els.languageSelect.value);
  }
});

function encodeWav(chunks, sampleRate) {
  if (!chunks.length) return null;
  const totalLen = chunks.reduce((acc, c) => acc + c.length, 0);
  const buffer = new ArrayBuffer(44 + totalLen * 2);
  const view = new DataView(buffer);
  const writeStr = (offset, str) => {
    for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + totalLen * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, totalLen * 2, true);

  let offset = 44;
  for (const chunk of chunks) {
    for (let i = 0; i < chunk.length; i++) {
      const s = Math.max(-1, Math.min(1, chunk[i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      offset += 2;
    }
  }
  return new Blob([buffer], { type: "audio/wav" });
}

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

init();
