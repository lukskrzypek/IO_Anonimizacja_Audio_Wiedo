(() => {
  const TOTAL_DURATION_MS = 60000;
  const ALLOWED_EXTENSIONS = [".mp4", ".mov", ".mkv", ".webm", ".wav", ".mp3"];
  const MAX_FILE_SIZE_BYTES = 2 * 1024 * 1024 * 1024; // 2 GB

  const state = {
    i18n: {},
    session: null,
    jobId: "job_001",
    selectedFile: null,
    fileValid: true,
    detections: [],
    activeTab: "pending",
    currentTimeMs: 13000,
    selectedDetId: null,
    playTimer: null,
    pollTimer: null,
  };

  async function loadTranslations() {
    const res = await fetch("/static/i18n_pl.json");
    state.i18n = await res.json();
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.getAttribute("data-i18n");
      if (state.i18n[key]) {
        el.textContent = state.i18n[key];
      }
    });
  }

  function t(key) {
    return state.i18n[key] || key;
  }

  function formatTime(ms) {
    const totalSec = ms / 1000;
    const mins = Math.floor(totalSec / 60);
    const secs = (totalSec % 60).toFixed(1).padStart(4, "0");
    return `${String(mins).padStart(2, "0")}:${secs}`;
  }

  function formatBytes(bytes) {
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  function showGlobalStatus(text, isError = false) {
    const banner = document.getElementById("global-status");
    banner.textContent = text;
    banner.classList.toggle("status-banner-error", isError);
    banner.hidden = false;
  }

  function setFieldError(inputId, errorBoxId, message) {
    const input = inputId ? document.getElementById(inputId) : null;
    const box = document.getElementById(errorBoxId);
    if (message) {
      box.textContent = message;
      box.hidden = false;
      if (input) input.setAttribute("aria-invalid", "true");
    } else {
      box.textContent = "";
      box.hidden = true;
      if (input) input.removeAttribute("aria-invalid");
    }
  }

  function validateFile(file) {
    if (!file) {
      state.fileValid = true;
      setFieldError("input-file", "file-error", "");
      return true;
    }

    const dotIdx = file.name.lastIndexOf(".");
    const ext = dotIdx !== -1 ? file.name.slice(dotIdx).toLowerCase() : "";

    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      state.fileValid = false;
      setFieldError(
        "input-file",
        "file-error",
        `Błąd: nieobsługiwany format pliku (${ext || "brak rozszerzenia"}). Wybierz plik MP4, MOV, MKV, WEBM, WAV lub MP3.`
      );
      return false;
    }

    if (file.size === 0) {
      state.fileValid = false;
      setFieldError("input-file", "file-error", "Błąd: wybrany plik jest pusty (0 B).");
      return false;
    }

    if (file.size > MAX_FILE_SIZE_BYTES) {
      state.fileValid = false;
      setFieldError(
        "input-file",
        "file-error",
        `Błąd: plik przekracza maksymalny rozmiar 2 GB (wybrano: ${formatBytes(file.size)}).`
      );
      return false;
    }

    state.fileValid = true;
    setFieldError("input-file", "file-error", "");
    return true;
  }

  function validateRetention() {
    const input = document.getElementById("input-retention");
    const raw = input.value.trim();
    const val = Number(raw);

    if (!raw || !Number.isInteger(val) || val < 5 || val > 30) {
      setFieldError(
        "input-retention",
        "retention-error",
        "Błąd: okres retencji musi być liczbą całkowitą z przedziału od 5 do 30 dni."
      );
      return false;
    }

    setFieldError("input-retention", "retention-error", "");
    return true;
  }

  function validateScope() {
    const checked = document.querySelectorAll('input[name="scope"]:checked');
    if (checked.length === 0) {
      setFieldError(
        null,
        "scope-error",
        "Błąd: wybierz co najmniej jeden zakres anonimizacji (Twarz, Tekst lub Audio)."
      );
      return false;
    }
    setFieldError(null, "scope-error", "");
    return true;
  }

  function updateJobProgressUI(status, progress) {
    const statusLabels = {
      queued: t("job_status_queued"),
      running: t("job_status_running"),
      review: t("job_status_review"),
      published: t("job_status_published"),
      rejected: t("job_status_rejected"),
      error: t("job_status_error"),
    };

    const pct = Math.max(0, Math.min(100, Number(progress) || 0));
    document.getElementById("job-status-text").textContent =
      statusLabels[status] || status;
    document.getElementById("job-progress-percent").textContent = `${pct}%`;

    const bar = document.getElementById("job-progress-bar");
    bar.value = pct;
    bar.textContent = `${pct}%`;
  }

  function startJobPolling(jobId) {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }

    const submitBtn = document.getElementById("btn-anonymize");
    submitBtn.disabled = true;

    const pollOnce = async () => {
      try {
        const res = await fetch(`/jobs/${jobId}`);
        if (!res.ok) {
          clearInterval(state.pollTimer);
          state.pollTimer = null;
          submitBtn.disabled = false;
          showGlobalStatus("Nie udało się pobrać statusu zadania.", true);
          return;
        }

        const data = await res.json();
        updateJobProgressUI(data.status, data.progress);

        if (data.status === "review" || data.status === "published" || data.progress >= 100) {
          clearInterval(state.pollTimer);
          state.pollTimer = null;
          submitBtn.disabled = false;
          await Promise.all([fetchDetections(), fetchReport()]);
          showGlobalStatus(t("status_msg_anonymized"));
        } else if (data.status === "error" || data.status === "rejected") {
          clearInterval(state.pollTimer);
          state.pollTimer = null;
          submitBtn.disabled = false;
          showGlobalStatus("Przetwarzanie zadania zakończyło się błędem.", true);
        }
      } catch (err) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        submitBtn.disabled = false;
        showGlobalStatus("Błąd połączenia z serwerem podczas sprawdzania postępu.", true);
      }
    };

    pollOnce();
    state.pollTimer = setInterval(pollOnce, 600);
  }

  document.getElementById("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("login-error");
    errBox.hidden = true;

    const login = document.getElementById("input-login").value.trim();
    const password = document.getElementById("input-password").value;
    const totp_code = document.getElementById("input-totp").value.trim();

    const res = await fetch("/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ login, password, totp_code }),
    });

    const data = await res.json();
    if (!res.ok) {
      errBox.textContent = data.detail?.message_pl || "Błąd logowania.";
      errBox.hidden = false;
      return;
    }

    state.session = data;
    enterWorkspace();
  });

  async function enterWorkspace() {
    document.getElementById("login-screen").hidden = true;
    document.getElementById("app-screen").hidden = false;

    const userInfo = document.getElementById("user-info");
    userInfo.textContent = `${t("user_badge_prefix")} ${state.session.user} (${state.session.role})`;

    const btnRestore = document.getElementById("btn-restore");
    btnRestore.disabled = state.session.role !== "authorized";

    await Promise.all([fetchDetections(), fetchReport()]);
    document.getElementById("input-file").focus();
  }

  document.getElementById("btn-logout").addEventListener("click", () => {
    state.session = null;
    if (state.playTimer) clearInterval(state.playTimer);
    if (state.pollTimer) clearInterval(state.pollTimer);
    document.getElementById("app-screen").hidden = true;
    document.getElementById("login-screen").hidden = false;
    document.getElementById("input-login").focus();
  });

  async function fetchDetections() {
    const res = await fetch(`/jobs/${state.jobId}/detections`);
    state.detections = await res.json();
    renderAll();
  }

  async function fetchReport() {
    const res = await fetch(`/jobs/${state.jobId}/report`);
    const report = await res.json();
    const container = document.getElementById("report-stats");
    const items = [
      { label: "Plik", val: report.file },
      { label: "Twarze", val: report.faces },
      { label: "Tablice", val: report.plates },
      { label: "Tekst", val: report.text },
      { label: "Mowa", val: report.speech },
      { label: "Łącznie", val: report.anonymized_total },
    ];
    container.innerHTML = items
      .map(
        (i) =>
          `<div class="report-card"><dt>${i.label}</dt><dd>${i.val}</dd></div>`
      )
      .join("");
  }

  document.getElementById("input-file").addEventListener("change", (e) => {
    const file = e.target.files[0] || null;
    state.selectedFile = file;
    const isValid = validateFile(file);

    if (file) {
      document.getElementById("current-file-label").textContent = `${file.name} (${formatBytes(file.size)})`;
      if (isValid) {
        document.getElementById("preview-file-caption").textContent = `PODGLĄD WIDEO: ${file.name}`;
      }
    } else {
      document.getElementById("current-file-label").textContent = "reportaz_01.mp4";
      document.getElementById("preview-file-caption").textContent = "PODGLĄD WIDEO: reportaz_01.mp4";
    }
  });

  document.getElementById("input-retention").addEventListener("input", () => {
    validateRetention();
  });

  document.querySelectorAll('input[name="scope"]').forEach((cb) => {
    cb.addEventListener("change", () => {
      validateScope();
    });
  });

  document.getElementById("job-config-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const summaryBox = document.getElementById("form-error-summary");
    summaryBox.hidden = true;

    const okFile = validateFile(state.selectedFile);
    const okScope = validateScope();
    const okRetention = validateRetention();

    if (!okFile || !okScope || !okRetention) {
      summaryBox.textContent = "Formularz zawiera błędy walidacji. Popraw zaznaczone pola przed uruchomieniem.";
      summaryBox.hidden = false;
      if (!okFile) document.getElementById("input-file").focus();
      else if (!okScope) document.getElementById("scope-face").focus();
      else document.getElementById("input-retention").focus();
      return;
    }

    const scopes = Array.from(
      document.querySelectorAll('input[name="scope"]:checked')
    ).map((cb) => cb.value);

    const voice_mode = document.querySelector(
      'input[name="voice_mode"]:checked'
    ).value;
    const retention_days = parseInt(
      document.getElementById("input-retention").value,
      10
    );

    const config = {
      scope: scopes,
      voice_mode,
      retention_days,
      language: "pl",
    };

    const formData = new FormData();
    formData.append("config", JSON.stringify(config));
    if (state.selectedFile) {
      formData.append("file", state.selectedFile);
    }

    const res = await fetch("/jobs", {
      method: "POST",
      body: formData,
    });

    const data = await res.json();
    if (!res.ok) {
      const msg = data.detail?.message_pl || data.message_pl || "Błąd konfiguracji zadania.";
      summaryBox.textContent = msg;
      summaryBox.hidden = false;
      showGlobalStatus(msg, true);
      return;
    }

    state.jobId = data.job_id || "job_001";
    updateJobProgressUI("queued", 0);
    showGlobalStatus(t("status_msg_job_started"));
    startJobPolling(state.jobId);
  });

  const slider = document.getElementById("timeline-slider");
  slider.addEventListener("input", (e) => {
    state.currentTimeMs = parseInt(e.target.value, 10);
    renderPreviewAndTimeline();
  });

  document.getElementById("btn-play-pause").addEventListener("click", () => {
    if (state.playTimer) {
      clearInterval(state.playTimer);
      state.playTimer = null;
      return;
    }
    state.playTimer = setInterval(() => {
      state.currentTimeMs = (state.currentTimeMs + 500) % TOTAL_DURATION_MS;
      slider.value = state.currentTimeMs;
      renderPreviewAndTimeline();
    }, 500);
  });

  document.getElementById("btn-add-manual").addEventListener("click", async () => {
    const payload = {
      type: "face",
      start_ms: state.currentTimeMs,
      end_ms: Math.min(state.currentTimeMs + 4000, TOTAL_DURATION_MS),
      bbox: [0.42, 0.35, 0.12, 0.16],
      label: "manual_mask",
    };

    const res = await fetch(`/jobs/${state.jobId}/detections`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (res.ok) {
      const created = await res.json();
      state.detections.push(created);
      state.selectedDetId = created.id;
      renderAll();
      showGlobalStatus(t("status_msg_manual_added"));
    }
  });

  const tabButtons = document.querySelectorAll(".tab-btn");
  tabButtons.forEach((btn, idx) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.filter));
    btn.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        const nextIdx = (idx + 1) % tabButtons.length;
        tabButtons[nextIdx].focus();
        switchTab(tabButtons[nextIdx].dataset.filter);
      }
    });
  });

  function switchTab(filter) {
    state.activeTab = filter;
    tabButtons.forEach((b) => {
      const isActive = b.dataset.filter === filter;
      b.classList.toggle("active", isActive);
      b.setAttribute("aria-selected", String(isActive));
    });
    renderDetectionList();
  }

  async function updateDetectionStatus(detId, newStatus) {
    const res = await fetch(`/jobs/${state.jobId}/detections/${detId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: newStatus }),
    });
    if (res.ok) {
      const updated = await res.json();
      const idx = state.detections.findIndex((d) => d.id === detId);
      if (idx !== -1) state.detections[idx] = updated;
      renderAll();
    }
  }

  document.getElementById("btn-approve-job").addEventListener("click", async () => {
    const res = await fetch(`/jobs/${state.jobId}/approve`, { method: "POST" });
    if (res.ok) {
      updateJobProgressUI("published", 100);
      showGlobalStatus(t("status_msg_published"));
    }
  });

  document.getElementById("btn-reject-job").addEventListener("click", () => {
    updateJobProgressUI("rejected", 100);
    showGlobalStatus(t("status_msg_rejected"));
  });

  const restoreDialog = document.getElementById("restore-dialog");
  document.getElementById("btn-restore").addEventListener("click", () => {
    document.getElementById("restore-error").hidden = true;
    document.getElementById("restore-totp").value = "";
    restoreDialog.showModal();
  });

  document.getElementById("btn-cancel-restore").addEventListener("click", () => {
    restoreDialog.close();
  });

  document.getElementById("restore-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("restore-error");
    errBox.hidden = true;

    const totp_code = document.getElementById("restore-totp").value.trim();
    const res = await fetch(`/jobs/${state.jobId}/restore`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-User-Role": state.session?.role || "editor",
      },
      body: JSON.stringify({ totp_code }),
    });

    const data = await res.json();
    if (!res.ok) {
      errBox.textContent = data.detail?.message_pl || "Błąd autoryzacji.";
      errBox.hidden = false;
      return;
    }

    restoreDialog.close();
    showGlobalStatus(data.message_pl);
  });

  function renderAll() {
    renderPreviewAndTimeline();
    renderDetectionList();
  }

  function renderPreviewAndTimeline() {
    document.getElementById("time-display").textContent = `${formatTime(
      state.currentTimeMs
    )} / ${formatTime(TOTAL_DURATION_MS)}`;

    const activeDets = state.detections.filter(
      (d) =>
        d.status !== "rejected" &&
        state.currentTimeMs >= d.start_ms &&
        state.currentTimeMs <= d.end_ms
    );

    const overlay = document.getElementById("bbox-overlay");
    overlay.innerHTML = "";
    activeDets.forEach((det) => {
      if (!det.bbox) return;
      const [x, y, w, h] = det.bbox;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `bbox-item ${det.status === "approved" ? "approved" : ""} ${
        state.selectedDetId === det.id ? "active-highlight" : ""
      }`;
      btn.style.left = `${x * 100}%`;
      btn.style.top = `${y * 100}%`;
      btn.style.width = `${w * 100}%`;
      btn.style.height = `${h * 100}%`;
      btn.setAttribute(
        "aria-label",
        `Wykrycie ${det.id}: ${t("type_" + det.type)}, status ${det.status}`
      );
      btn.innerHTML = `<span class="bbox-tag">${t("type_" + det.type)}</span>`;
      btn.addEventListener("click", () => {
        state.selectedDetId = det.id;
        renderAll();
      });
      overlay.appendChild(btn);
    });

    const markers = document.getElementById("timeline-markers");
    markers.innerHTML = "";
    state.detections
      .filter((d) => d.status !== "rejected")
      .forEach((det) => {
        const leftPct = (det.start_ms / TOTAL_DURATION_MS) * 100;
        const widthPct = Math.max(
          ((det.end_ms - det.start_ms) / TOTAL_DURATION_MS) * 100,
          1.5
        );
        const marker = document.createElement("button");
        marker.type = "button";
        marker.className = `marker-bar ${det.status === "approved" ? "approved" : ""}`;
        marker.style.left = `${leftPct}%`;
        marker.style.width = `${widthPct}%`;
        marker.setAttribute(
          "aria-label",
          `Przejdź do wykrycia ${det.id} (${formatTime(det.start_ms)})`
        );
        marker.addEventListener("click", () => {
          state.currentTimeMs = det.start_ms;
          state.selectedDetId = det.id;
          slider.value = state.currentTimeMs;
          renderAll();
        });
        markers.appendChild(marker);
      });
  }

  function renderDetectionList() {
    const pendingList = state.detections.filter(
      (d) => d.status === "auto" || d.status === "manual"
    );
    const approvedList = state.detections.filter((d) => d.status === "approved");

    document.getElementById("count-pending").textContent = pendingList.length;
    document.getElementById("count-approved").textContent = approvedList.length;

    const visibleItems =
      state.activeTab === "pending" ? pendingList : approvedList;
    const ul = document.getElementById("detections-list");
    ul.innerHTML = "";

    if (visibleItems.length === 0) {
      const li = document.createElement("li");
      li.textContent = t("empty_list");
      ul.appendChild(li);
      return;
    }

    visibleItems.forEach((det) => {
      const li = document.createElement("li");
      li.className = `det-card ${
        state.selectedDetId === det.id ? "selected" : ""
      }`;

      const labelInfo = det.label ? ` [${det.label}]` : "";
      li.innerHTML = `
        <div class="det-header">
          <span>${t("type_" + det.type)}${labelInfo}</span>
          <span>#${det.id}</span>
        </div>
        <div class="det-meta">
          Czas: ${formatTime(det.start_ms)} – ${formatTime(det.end_ms)} | Pewność: ${Math.round(
        det.confidence * 100
      )}% | Status: ${det.status}
        </div>
        <div class="det-actions">
          ${
            det.status !== "approved"
              ? `<button type="button" class="btn btn-success btn-approve-item">${t(
                  "btn_det_approve"
                )}</button>`
              : ""
          }
          <button type="button" class="btn btn-danger btn-reject-item">${t(
            "btn_det_reject"
          )}</button>
        </div>
      `;

      li.addEventListener("click", (e) => {
        if (e.target.tagName === "BUTTON") return;
        state.currentTimeMs = det.start_ms;
        state.selectedDetId = det.id;
        slider.value = state.currentTimeMs;
        renderAll();
      });

      const approveBtn = li.querySelector(".btn-approve-item");
      if (approveBtn) {
        approveBtn.addEventListener("click", () =>
          updateDetectionStatus(det.id, "approved")
        );
      }

      li.querySelector(".btn-reject-item").addEventListener("click", () =>
        updateDetectionStatus(det.id, "rejected")
      );

      ul.appendChild(li);
    });
  }

  loadTranslations();
})();