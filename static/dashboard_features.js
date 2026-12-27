const featureState = {
  activeView: "drafts",
  analytics: null,
  videoStatus: null,
  quota: null,
  selectedUpload: null,
  pendingDraftId: "",
};

function fEscapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fFormatNum(num) {
  return Number(num || 0).toLocaleString("id-ID");
}

function fShowToast(message, isError = false) {
  if (typeof showToast === "function") {
    showToast(message, isError);
    return;
  }
  alert(message);
}

// ============================================================
// QUOTA & PAKET FREE / PRO
// ============================================================

function renderQuotaUI(q) {
  if (!q) return;
  featureState.quota = q;
  const badge = document.getElementById("quotaHeaderBadge");
  const upgradeBtn = document.getElementById("btnOpenUpgradeModal");
  const proActiveNote = document.getElementById("proActiveBox");
  const proForm = document.getElementById("proActivateForm");

  if (q.is_pro) {
    if (badge) {
      badge.className = "px-2.5 py-1 rounded-lg bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 font-medium";
      badge.textContent = "Paket Pro · Unlimited";
    }
    if (upgradeBtn) upgradeBtn.textContent = "Kelola Pro";
    if (proActiveNote) proActiveNote.classList.remove("hidden");
    if (proForm) proForm.classList.add("hidden");
  } else {
    const pub = (q.usage && q.usage.publish) || 0;
    const vid = (q.usage && q.usage.video) || 0;
    const lim = q.daily_limit || 5;
    if (badge) {
      const warn = pub >= lim || vid >= lim;
      badge.className = warn
        ? "px-2.5 py-1 rounded-lg bg-rose-500/15 text-rose-300 border border-rose-500/30 font-medium"
        : "px-2.5 py-1 rounded-lg bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 font-medium";
      badge.textContent = `Free · Publish ${pub}/${lim} · Video ${vid}/${lim}`;
    }
    if (upgradeBtn) upgradeBtn.textContent = "Upgrade Pro";
    if (proActiveNote) proActiveNote.classList.add("hidden");
    if (proForm) proForm.classList.remove("hidden");
  }
}

async function loadQuotaStatus() {
  try {
    const res = await fetch("/api/quota");
    const data = await res.json();
    renderQuotaUI(data);
  } catch (err) {
    // Abaikan jika server sedang restart
  }
}

function openUpgradeModal(reasonText = "") {
  const modal = document.getElementById("upgradeModal");
  const reasonEl = document.getElementById("upgradeReasonBanner");
  if (!modal) return;
  if (reasonEl) {
    if (reasonText) {
      reasonEl.textContent = reasonText;
      reasonEl.classList.remove("hidden");
    } else {
      reasonEl.classList.add("hidden");
    }
  }
  modal.classList.remove("hidden");
  loadQuotaStatus();
}

function closeUpgradeModal() {
  const modal = document.getElementById("upgradeModal");
  if (modal) modal.classList.add("hidden");
}

window.loadQuotaStatus = loadQuotaStatus;
window.openUpgradeModal = openUpgradeModal;

// ============================================================
// NAVIGASI 3 VIEW UTAMA
// ============================================================

function switchMainView(viewName) {
  featureState.activeView = viewName;

  ["drafts", "analytics", "video"].forEach(v => {
    const el = document.getElementById(`view-${v}`);
    if (el) el.classList.toggle("hidden", v !== viewName);
  });

  const filterBar = document.getElementById("draftFilterBar");
  if (filterBar) filterBar.classList.toggle("hidden", viewName !== "drafts");

  document.querySelectorAll("#mainNavTabs button[data-view]").forEach(btn => {
    const isActive = btn.dataset.view === viewName;
    btn.className = isActive
      ? "px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-indigo-600 text-white shadow cursor-pointer"
      : "px-3.5 py-1.5 rounded-lg text-xs font-medium text-slate-300 hover:bg-slate-800 border border-transparent hover:border-slate-700 transition cursor-pointer";
  });

  if (viewName === "analytics") {
    loadAnalytics();
  } else if (viewName === "video") {
    loadVideoWorkspace();
  }
}

window.openVideoEditorForDraft = async function (item) {
  featureState.pendingDraftId = item.id;
  switchMainView("video");
  await loadVideoWorkspace();

  const targetSel = document.getElementById("editTargetDraft");
  if (targetSel) targetSel.value = item.id;

  const hookText =
    (item.tiktok && item.tiktok.hook) ||
    (item.youtube && item.youtube.judul_seo) ||
    item.title ||
    "";
  const overlayInput = document.getElementById("editOverlayText");
  if (overlayInput && hookText) {
    overlayInput.value = hookText;
  }
  fShowToast(`Draf "${item.title.slice(0, 42)}..." siap ditautkan ke video.`);
};

window.unlinkDraftVideo = async function (draftId, filename, kind = "edited") {
  try {
    const res = await fetch("/api/video/unlink", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ draft_id: draftId, filename, kind }),
    });
    if (!res.ok) throw new Error("Gagal melepas tautan video.");
    fShowToast("Tautan video dari draf dilepas.");
    if (typeof loadDrafts === "function") await loadDrafts();
    if (featureState.activeView === "video") await loadVideoWorkspace();
  } catch (err) {
    fShowToast(err.message || "Gagal melepas tautan.", true);
  }
};

// ============================================================
// ANALITIK
// ============================================================

function renderBarRows(rows, labelKey, valueKey, barClass) {
  if (!rows.length) {
    return `<p class="text-xs text-slate-500">Belum ada data.</p>`;
  }
  const maxVal = Math.max(...rows.map(r => Number(r[valueKey] || 0)), 1);
  return rows.map(r => {
    const val = Number(r[valueKey] || 0);
    const pct = Math.max(4, Math.round((val / maxVal) * 100));
    return `
      <div class="space-y-1">
        <div class="flex items-center justify-between text-xs">
          <span class="text-slate-300 truncate pr-2">${fEscapeHtml(r[labelKey])}</span>
          <span class="text-slate-100 font-semibold">${fFormatNum(val)}</span>
        </div>
        <div class="w-full h-2 rounded-full bg-slate-800 overflow-hidden">
          <div class="h-full rounded-full ${barClass}" style="width: ${pct}%"></div>
        </div>
      </div>
    `;
  }).join("");
}

function renderAnalyticsView(data) {
  const s = data.summary || {};
  const p = data.performance_summary || {};

  document.getElementById("anTotalDrafts").textContent = fFormatNum(s.total_drafts);
  document.getElementById("anPublishRate").textContent = `${s.publish_rate || 0}%`;
  document.getElementById("anPublishedSub").textContent = `${fFormatNum(s.published_count)} terbit · ${fFormatNum(s.with_linked_video || 0)} punya video`;
  document.getElementById("anTotalViews").textContent = fFormatNum(p.total_views);
  document.getElementById("anTrackedSub").textContent = `${fFormatNum(p.tracked_posts)} postingan tercatat`;
  document.getElementById("anAvgEngagement").textContent = `${p.avg_engagement_rate || 0}%`;
  document.getElementById("anEngageSub").textContent = `${fFormatNum(p.total_likes)} likes · ${fFormatNum(p.total_comments)} komentar · ${fFormatNum(p.total_shares)} shares`;

  document.getElementById("chartDaily").innerHTML = renderBarRows(data.daily_counts || [], "date", "count", "bg-indigo-500");
  document.getElementById("chartSources").innerHTML = renderBarRows(data.source_counts || [], "source", "count", "bg-emerald-500");

  const statusRows = Object.entries(data.status_counts || {}).map(([label, count]) => ({ label, count }));
  document.getElementById("chartStatus").innerHTML = renderBarRows(statusRows, "label", "count", "bg-sky-500");

  const selectEl = document.getElementById("metricDraftSelect");
  const prevVal = selectEl.value;
  const options = data.draft_options || [];
  selectEl.innerHTML = `<option value="">-- Pilih Draf Konten --</option>` +
    options.map(opt => `<option value="${fEscapeHtml(opt.id)}">[${fEscapeHtml(opt.date)}] ${fEscapeHtml(opt.title)}</option>`).join("");
  if (options.some(o => o.id === prevVal)) selectEl.value = prevVal;

  const tbody = document.getElementById("metricsTableBody");
  const records = data.performance_records || [];
  if (!records.length) {
    tbody.innerHTML = `
      <tr>
        <td colspan="7" class="py-6 text-center text-xs text-slate-500">
          Belum ada catatan performa. Gunakan form di sebelah kiri untuk mencatat Views/Likes setelah konten dipublikasikan.
        </td>
      </tr>
    `;
    return;
  }

  tbody.innerHTML = records.map(r => `
    <tr class="border-t border-slate-800 hover:bg-slate-800/40">
      <td class="py-2.5 pr-3">
        <div class="text-xs font-medium text-slate-100 line-clamp-1">${fEscapeHtml(r.title)}</div>
        <div class="text-[11px] text-slate-400">${fEscapeHtml(r.updated_at)} ${r.post_url ? `· <a href="${fEscapeHtml(r.post_url)}" target="_blank" rel="noopener noreferrer" class="text-indigo-400 hover:underline">Buka Post ↗</a>` : ""}</div>
      </td>
      <td class="py-2.5 px-2 text-xs text-indigo-300 font-medium">${fEscapeHtml(r.platform)}</td>
      <td class="py-2.5 px-2 text-xs text-right font-mono">${fFormatNum(r.views)}</td>
      <td class="py-2.5 px-2 text-xs text-right font-mono">${fFormatNum(r.likes)}</td>
      <td class="py-2.5 px-2 text-xs text-right font-mono">${fFormatNum(r.comments)}</td>
      <td class="py-2.5 px-2 text-xs text-right font-semibold text-emerald-300">${r.engagement_rate}%</td>
      <td class="py-2.5 pl-2 text-right">
        <button type="button" data-del-metric="${fEscapeHtml(r.record_key)}" class="px-2 py-1 rounded text-[11px] bg-rose-500/15 hover:bg-rose-500/30 text-rose-300 border border-rose-500/30 cursor-pointer">
          Hapus
        </button>
      </td>
    </tr>
  `).join("");

  tbody.querySelectorAll("button[data-del-metric]").forEach(btn => {
    btn.addEventListener("click", async () => {
      await deleteMetricRecord(btn.dataset.delMetric);
    });
  });
}

async function loadAnalytics() {
  try {
    const res = await fetch("/api/analytics");
    const data = await res.json();
    featureState.analytics = data;
    renderAnalyticsView(data);
    populateVideoDraftDropdowns(data.draft_options || []);
    if (data.quota) renderQuotaUI(data.quota);
  } catch (err) {
    fShowToast("Gagal memuat data analitik.", true);
  }
}

async function saveMetricForm(e) {
  e.preventDefault();
  const payload = {
    item_id: document.getElementById("metricDraftSelect").value,
    platform: document.getElementById("metricPlatform").value,
    views: Number(document.getElementById("metricViews").value || 0),
    likes: Number(document.getElementById("metricLikes").value || 0),
    comments: Number(document.getElementById("metricComments").value || 0),
    shares: Number(document.getElementById("metricShares").value || 0),
    post_url: document.getElementById("metricPostUrl").value.trim(),
  };

  if (!payload.item_id) {
    fShowToast("Pilih draf konten terlebih dahulu.", true);
    return;
  }

  try {
    const res = await fetch("/api/analytics/metrics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const out = await res.json();
    if (!res.ok) throw new Error(out.detail || "Gagal menyimpan metrik");
    fShowToast("Metrik performa tersimpan!");
    document.getElementById("metricForm").reset();
    await loadAnalytics();
  } catch (err) {
    fShowToast(err.message || "Gagal menyimpan metrik.", true);
  }
}

async function deleteMetricRecord(recordKey) {
  try {
    await fetch("/api/analytics/metrics/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ record_key: recordKey }),
    });
    fShowToast("Catatan performa dihapus.");
    await loadAnalytics();
  } catch (err) {
    fShowToast("Gagal menghapus catatan.", true);
  }
}

// ============================================================
// EDITOR VIDEO, IMPOR LINK & PENAUTAN KE DRAF
// ============================================================

function populateVideoDraftDropdowns(draftOptions) {
  const hookSel = document.getElementById("videoHookDraftSelect");
  if (hookSel) {
    hookSel.innerHTML = `<option value="">-- Ambil Hook / Judul dari Draf AI --</option>` +
      draftOptions.map(d => {
        const text = d.tiktok_hook || d.youtube_title || d.title;
        return `<option value="${fEscapeHtml(text)}">[${fEscapeHtml(d.date)}] ${fEscapeHtml(d.title)}</option>`;
      }).join("");
  }

  const targetSel = document.getElementById("editTargetDraft");
  if (targetSel) {
    const prev = featureState.pendingDraftId || targetSel.value;
    targetSel.innerHTML = `<option value="">-- Tanpa Tautan Draf (Mandiri) --</option>` +
      draftOptions.map(d => `<option value="${fEscapeHtml(d.id)}">[${fEscapeHtml(d.date)}] ${fEscapeHtml(d.title)}</option>`).join("");
    if (prev && draftOptions.some(d => d.id === prev)) {
      targetSel.value = prev;
    }
    featureState.pendingDraftId = "";
  }
}

function selectUploadedVideo(video) {
  featureState.selectedUpload = video;
  const player = document.getElementById("sourceVideoPlayer");
  const label = document.getElementById("selectedVideoLabel");
  const startInput = document.getElementById("editStartTime");
  const endInput = document.getElementById("editEndTime");

  if (!video) {
    player.removeAttribute("src");
    player.load();
    label.textContent = "Belum ada video dipilih.";
    startInput.value = "0";
    endInput.value = "";
    return;
  }

  player.src = video.url;
  player.load();
  const dims = video.width && video.height ? `${video.width}x${video.height}` : "resolusi otomatis";
  label.textContent = `${video.filename} · ${video.duration || 0} dtk · ${dims} · ${video.size_mb} MB`;
  startInput.value = "0";
  endInput.value = video.duration ? String(video.duration) : "";
  renderVideoLists();
}

function renderVideoLists() {
  const status = featureState.videoStatus;
  if (!status) return;

  const ffBadge = document.getElementById("ffmpegStatusBadge");
  if (status.ffmpeg_available) {
    ffBadge.className = "px-2.5 py-1 rounded-lg text-xs font-medium bg-emerald-500/15 text-emerald-300 border border-emerald-500/30";
    ffBadge.textContent = "FFmpeg Aktif";
  } else {
    ffBadge.className = "px-2.5 py-1 rounded-lg text-xs font-medium bg-amber-500/15 text-amber-300 border border-amber-500/30";
    ffBadge.textContent = "FFmpeg Belum Terpasang";
  }

  const ytBadge = document.getElementById("ytdlpStatusBadge");
  if (ytBadge) {
    if (status.ytdlp_available) {
      ytBadge.className = "px-2.5 py-1 rounded-lg text-xs font-medium bg-emerald-500/15 text-emerald-300 border border-emerald-500/30";
      ytBadge.textContent = "yt-dlp Aktif";
    } else {
      ytBadge.className = "px-2.5 py-1 rounded-lg text-xs font-medium bg-amber-500/15 text-amber-300 border border-amber-500/30";
      ytBadge.textContent = "yt-dlp Belum Terpasang (pip install yt-dlp)";
    }
  }

  const uploadsEl = document.getElementById("uploadedVideosList");
  const uploads = status.uploads || [];
  if (!uploads.length) {
    uploadsEl.innerHTML = `<p class="text-xs text-slate-500">Belum ada video diunggah atau diimpor.</p>`;
  } else {
    uploadsEl.innerHTML = uploads.map(v => {
      const active = featureState.selectedUpload && featureState.selectedUpload.filename === v.filename;
      const cls = active
        ? "bg-indigo-600/20 border-indigo-500"
        : "bg-slate-950/70 border-slate-800 hover:border-slate-700";
      return `
        <div class="p-2.5 rounded-xl border ${cls} flex items-center justify-between gap-2">
          <button type="button" data-pick-upload="${fEscapeHtml(v.filename)}" class="text-left flex-1 min-w-0 cursor-pointer">
            <div class="text-xs font-medium text-slate-100 truncate">${fEscapeHtml(v.filename)}</div>
            <div class="text-[11px] text-slate-400">${v.duration || 0} dtk · ${v.size_mb} MB · ${fEscapeHtml(v.modified_at)}</div>
          </button>
          <button type="button" data-del-video="uploads::${fEscapeHtml(v.filename)}" class="px-2 py-1 rounded text-[11px] bg-rose-500/15 hover:bg-rose-500/30 text-rose-300 cursor-pointer">
            Hapus
          </button>
        </div>
      `;
    }).join("");

    uploadsEl.querySelectorAll("button[data-pick-upload]").forEach(btn => {
      btn.addEventListener("click", () => {
        const found = uploads.find(x => x.filename === btn.dataset.pickUpload);
        if (found) selectUploadedVideo(found);
      });
    });
  }

  const editedEl = document.getElementById("editedVideosList");
  const edited = status.edited || [];
  if (!edited.length) {
    editedEl.innerHTML = `<p class="text-xs text-slate-500">Belum ada hasil render video.</p>`;
  } else {
    editedEl.innerHTML = edited.map(v => `
      <div class="p-3 rounded-xl bg-slate-950/70 border border-slate-800 flex flex-wrap items-center justify-between gap-2">
        <div class="min-w-0 flex-1">
          <div class="text-xs font-medium text-slate-100 truncate">${fEscapeHtml(v.filename)}</div>
          <div class="text-[11px] text-slate-400">${v.duration || 0} dtk · ${v.width}x${v.height} · ${v.size_mb} MB</div>
        </div>
        <div class="flex flex-wrap items-center gap-1.5">
          <button type="button" data-preview-edited="${fEscapeHtml(v.url)}" class="px-2.5 py-1 rounded-md text-xs bg-slate-800 hover:bg-slate-700 text-slate-200 cursor-pointer">Putar</button>
          <button type="button" data-link-edited="${fEscapeHtml(v.filename)}" class="px-2.5 py-1 rounded-md text-xs bg-emerald-600/20 hover:bg-emerald-600/35 text-emerald-300 border border-emerald-500/30 cursor-pointer">Tautkan ke Draf</button>
          <a href="${fEscapeHtml(v.download_url)}" class="px-2.5 py-1 rounded-md text-xs bg-indigo-600 hover:bg-indigo-500 text-white font-medium">Unduh MP4</a>
          <button type="button" data-del-video="edited::${fEscapeHtml(v.filename)}" class="px-2.5 py-1 rounded-md text-xs bg-rose-500/15 hover:bg-rose-500/30 text-rose-300 cursor-pointer">Hapus</button>
        </div>
      </div>
    `).join("");

    editedEl.querySelectorAll("button[data-preview-edited]").forEach(btn => {
      btn.addEventListener("click", () => {
        const outPlayer = document.getElementById("editedVideoPlayer");
        const box = document.getElementById("editedPreviewBox");
        outPlayer.src = btn.dataset.previewEdited;
        outPlayer.load();
        box.classList.remove("hidden");
      });
    });

    editedEl.querySelectorAll("button[data-link-edited]").forEach(btn => {
      btn.addEventListener("click", async () => {
        const draftId = document.getElementById("editTargetDraft").value;
        if (!draftId) {
          fShowToast("Pilih draf tujuan di dropdown 'Tautkan ke Kartu Draf' terlebih dahulu.", true);
          return;
        }
        await linkEditedVideoToDraft(draftId, btn.dataset.linkEdited);
      });
    });
  }

  document.querySelectorAll("button[data-del-video]").forEach(btn => {
    btn.addEventListener("click", async () => {
      const [kind, filename] = btn.dataset.delVideo.split("::");
      await deleteVideoFile(kind, filename);
    });
  });
}

async function linkEditedVideoToDraft(draftId, filename) {
  try {
    const res = await fetch("/api/video/link", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ draft_id: draftId, filename, kind: "edited" }),
    });
    const out = await res.json();
    if (!res.ok) throw new Error(out.detail || "Gagal menautkan video.");
    fShowToast("Video berhasil ditautkan ke kartu draf!");
    if (typeof loadDrafts === "function") await loadDrafts();
  } catch (err) {
    fShowToast(err.message || "Gagal menautkan video.", true);
  }
}

async function loadVideoWorkspace() {
  try {
    const [vRes, aRes] = await Promise.all([
      fetch("/api/video/status"),
      fetch("/api/analytics"),
    ]);
    featureState.videoStatus = await vRes.json();
    featureState.analytics = await aRes.json();
    populateVideoDraftDropdowns((featureState.analytics && featureState.analytics.draft_options) || []);
    if (featureState.videoStatus.quota) renderQuotaUI(featureState.videoStatus.quota);

    const uploads = featureState.videoStatus.uploads || [];
    if (!featureState.selectedUpload && uploads.length) {
      selectUploadedVideo(uploads[0]);
    } else if (
      featureState.selectedUpload &&
      !uploads.some(u => u.filename === featureState.selectedUpload.filename)
    ) {
      selectUploadedVideo(uploads[0] || null);
    } else {
      renderVideoLists();
    }
  } catch (err) {
    fShowToast("Gagal memuat ruang kerja video.", true);
  }
}

async function handleVideoUpload(e) {
  e.preventDefault();
  const input = document.getElementById("videoFileInput");
  const btn = document.getElementById("uploadVideoBtn");
  if (!input.files || !input.files.length) {
    fShowToast("Pilih file video terlebih dahulu.", true);
    return;
  }

  const formData = new FormData();
  formData.append("file", input.files[0]);

  btn.disabled = true;
  btn.textContent = "Mengunggah...";
  try {
    const res = await fetch("/api/video/upload", {
      method: "POST",
      body: formData,
    });
    const out = await res.json();
    if (!res.ok) throw new Error(out.detail || "Upload gagal.");
    input.value = "";
    fShowToast("Video berhasil diunggah!");
    await loadVideoWorkspace();
    if (out.video) selectUploadedVideo(out.video);
  } catch (err) {
    fShowToast(err.message || "Gagal mengunggah video.", true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Unggah File Video";
  }
}

async function handleVideoUrlImport(e) {
  e.preventDefault();
  const urlInput = document.getElementById("videoUrlInput");
  const btn = document.getElementById("importVideoUrlBtn");
  const rawUrl = urlInput.value.trim();
  if (!rawUrl) {
    fShowToast("Tempelkan link video sosmed terlebih dahulu.", true);
    return;
  }

  btn.disabled = true;
  btn.textContent = "Mengimpor...";
  try {
    const res = await fetch("/api/video/import-url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: rawUrl }),
    });
    const out = await res.json();
    if (res.status === 402) {
      fShowToast(out.detail || "Batas harian paket Free tercapai.", true);
      openUpgradeModal(out.detail);
      return;
    }
    if (!res.ok) throw new Error(out.detail || "Gagal mengimpor dari link.");

    urlInput.value = "";
    if (out.quota) renderQuotaUI(out.quota);
    fShowToast("Video berhasil diimpor dari link!");
    await loadVideoWorkspace();
    if (out.video) selectUploadedVideo(out.video);
  } catch (err) {
    fShowToast(err.message || "Gagal mengimpor video.", true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Impor dari Link";
  }
}

async function handleVideoRender(e) {
  e.preventDefault();
  if (!featureState.selectedUpload) {
    fShowToast("Unggah atau impor video sumber terlebih dahulu.", true);
    return;
  }

  const btn = document.getElementById("renderVideoBtn");
  const endRaw = document.getElementById("editEndTime").value.trim();
  const targetDraftId = document.getElementById("editTargetDraft").value.trim();

  const payload = {
    filename: featureState.selectedUpload.filename,
    start_time: Number(document.getElementById("editStartTime").value || 0),
    end_time: endRaw === "" ? null : Number(endRaw),
    aspect_ratio: document.getElementById("editAspectRatio").value,
    overlay_text: document.getElementById("editOverlayText").value,
    text_position: document.getElementById("editTextPosition").value,
    speed: Number(document.getElementById("editSpeed").value || 1.0),
    mute_audio: document.getElementById("editMuteAudio").checked,
    draft_id: targetDraftId || null,
    auto_mark_ready: document.getElementById("editAutoReady").checked,
  };

  btn.disabled = true;
  btn.textContent = "Memproses FFmpeg...";
  try {
    const res = await fetch("/api/video/edit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const out = await res.json();
    if (res.status === 402) {
      fShowToast(out.detail || "Batas harian paket Free tercapai.", true);
      openUpgradeModal(out.detail);
      return;
    }
    if (!res.ok) throw new Error(out.detail || "Render gagal.");

    if (out.quota) renderQuotaUI(out.quota);
    fShowToast(
      out.linked_draft_id
        ? "Video selesai diedit & langsung tertaut ke kartu draf!"
        : "Video selesai diedit!"
    );
    await loadVideoWorkspace();
    if (typeof loadDrafts === "function") await loadDrafts();

    if (out.video) {
      const outPlayer = document.getElementById("editedVideoPlayer");
      const box = document.getElementById("editedPreviewBox");
      const dlLink = document.getElementById("editedDownloadLink");
      outPlayer.src = out.video.url;
      outPlayer.load();
      dlLink.href = out.video.download_url;
      box.classList.remove("hidden");
    }
  } catch (err) {
    fShowToast(err.message || "Gagal memproses video.", true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Proses & Render MP4";
  }
}

async function deleteVideoFile(kind, filename) {
  try {
    const res = await fetch(`/api/video/file/${encodeURIComponent(kind)}/${encodeURIComponent(filename)}`, {
      method: "DELETE",
    });
    if (!res.ok) throw new Error("Gagal menghapus file.");
    fShowToast("Video dihapus.");
    await loadVideoWorkspace();
    if (typeof loadDrafts === "function") await loadDrafts();
  } catch (err) {
    fShowToast("Gagal menghapus video.", true);
  }
}

// ============================================================
// INISIALISASI EVENT
// ============================================================

document.addEventListener("DOMContentLoaded", () => {
  loadQuotaStatus();

  document.querySelectorAll("#mainNavTabs button[data-view]").forEach(btn => {
    btn.addEventListener("click", () => switchMainView(btn.dataset.view));
  });

  const openUpBtn = document.getElementById("btnOpenUpgradeModal");
  if (openUpBtn) openUpBtn.addEventListener("click", () => openUpgradeModal(""));

  const closeUpBtn = document.getElementById("btnCloseUpgradeModal");
  if (closeUpBtn) closeUpBtn.addEventListener("click", closeUpgradeModal);

  const proForm = document.getElementById("proActivateForm");
  if (proForm) {
    proForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const key = document.getElementById("proLicenseInput").value.trim();
      try {
        const res = await fetch("/api/quota/activate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ license_key: key }),
        });
        const out = await res.json();
        if (!res.ok) throw new Error(out.detail || "Aktivasi gagal.");
        document.getElementById("proLicenseInput").value = "";
        renderQuotaUI(out.quota);
        fShowToast(out.message || "Paket Pro aktif!");
        closeUpgradeModal();
      } catch (err) {
        fShowToast(err.message || "Kode lisensi tidak valid.", true);
      }
    });
  }

  const deactBtn = document.getElementById("btnDeactivatePro");
  if (deactBtn) {
    deactBtn.addEventListener("click", async () => {
      const res = await fetch("/api/quota/deactivate", { method: "POST" });
      const out = await res.json();
      if (out.quota) renderQuotaUI(out.quota);
      fShowToast("Kembali ke Paket Free.");
      closeUpgradeModal();
    });
  }

  const metricForm = document.getElementById("metricForm");
  if (metricForm) metricForm.addEventListener("submit", saveMetricForm);

  const uploadForm = document.getElementById("videoUploadForm");
  if (uploadForm) uploadForm.addEventListener("submit", handleVideoUpload);

  const urlImportForm = document.getElementById("videoUrlImportForm");
  if (urlImportForm) urlImportForm.addEventListener("submit", handleVideoUrlImport);

  const editForm = document.getElementById("videoEditForm");
  if (editForm) editForm.addEventListener("submit", handleVideoRender);

  const setStartBtn = document.getElementById("btnSetStartFromPlayer");
  if (setStartBtn) {
    setStartBtn.addEventListener("click", () => {
      const player = document.getElementById("sourceVideoPlayer");
      document.getElementById("editStartTime").value = (player.currentTime || 0).toFixed(1);
    });
  }

  const setEndBtn = document.getElementById("btnSetEndFromPlayer");
  if (setEndBtn) {
    setEndBtn.addEventListener("click", () => {
      const player = document.getElementById("sourceVideoPlayer");
      document.getElementById("editEndTime").value = (player.currentTime || 0).toFixed(1);
    });
  }

  const hookSelect = document.getElementById("videoHookDraftSelect");
  if (hookSelect) {
    hookSelect.addEventListener("change", () => {
      if (hookSelect.value) {
        document.getElementById("editOverlayText").value = hookSelect.value;
      }
    });
  }
});

// Drag & Drop Video + Pintasan Keyboard (/ untuk cari, Esc tutup modal)
document.addEventListener("DOMContentLoaded", () => {
  const dropzone = document.getElementById("videoDropzone");
  const fileInput = document.getElementById("videoFileInput");
  const fileNameLabel = document.getElementById("dropzoneFileName");

  if (dropzone && fileInput) {
    const updateLabel = () => {
      if (fileInput.files && fileInput.files.length) {
        const f = fileInput.files[0];
        fileNameLabel.textContent = `${f.name} (${(f.size / (1024 * 1024)).toFixed(1)} MB)`;
      }
    };
    fileInput.addEventListener("change", updateLabel);

    ["dragenter", "dragover"].forEach(evt => {
      dropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropzone.classList.add("dropzone-active");
      });
    });

    ["dragleave", "drop"].forEach(evt => {
      dropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropzone.classList.remove("dropzone-active");
      });
    });

    dropzone.addEventListener("drop", (e) => {
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
        fileInput.files = e.dataTransfer.files;
        updateLabel();
      }
    });
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeUpgradeModal();
    } else if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) {
      const search = document.getElementById("searchInput");
      if (search && featureState.activeView === "drafts") {
        e.preventDefault();
        search.focus();
      }
    }
  });
});

// ============================================================
// LIGHT / DARK MODE, MOBILE SIDEBAR & JUDUL HALAMAN DINAMIS
// ============================================================

document.addEventListener("DOMContentLoaded", () => {
  const htmlEl = document.documentElement;
  const themeBtn = document.getElementById("themeToggleBtn");
  const themeLabel = document.getElementById("themeToggleLabel");

  function applyTheme(mode) {
    const isLight = mode === "light";
    htmlEl.classList.toggle("light-theme", isLight);
    if (themeLabel) {
      themeLabel.innerHTML = isLight ? '<span class="inline-flex items-center gap-2"><svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/></svg><span>Mode Terang</span></span>' : '<span class="inline-flex items-center gap-2"><svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg><span>Mode Gelap</span></span>';
    }
    localStorage.setItem("autokreator_theme", isLight ? "light" : "dark");
  }

  applyTheme(localStorage.getItem("autokreator_theme") || "dark");

  if (themeBtn) {
    themeBtn.addEventListener("click", () => {
      const next = htmlEl.classList.contains("light-theme") ? "dark" : "light";
      applyTheme(next);
    });
  }

  // Mobile sidebar drawer
  const sidebar = document.getElementById("appSidebar");
  const backdrop = document.getElementById("sidebarBackdrop");
  const openBtn = document.getElementById("mobileMenuBtn");
  const closeBtn = document.getElementById("closeSidebarBtn");

  function toggleSidebar(open) {
    if (!sidebar || !backdrop) return;
    sidebar.classList.toggle("-translate-x-full", !open);
    backdrop.classList.toggle("hidden", !open);
  }

  if (openBtn) openBtn.addEventListener("click", () => toggleSidebar(true));
  if (closeBtn) closeBtn.addEventListener("click", () => toggleSidebar(false));
  if (backdrop) backdrop.addEventListener("click", () => toggleSidebar(false));

  // Perbarui judul halaman di topbar & tutup sidebar mobile saat pindah menu
  const pageTitle = document.getElementById("pageTitle");
  const titles = {
    drafts: "Draf Konten Harian",
    analytics: "Analitik & Performa Konten",
    video: "Studio Editor Video Lokal",
  };
  document.querySelectorAll("#mainNavTabs button[data-view]").forEach(btn => {
    btn.addEventListener("click", () => {
      if (pageTitle && titles[btn.dataset.view]) {
        pageTitle.textContent = titles[btn.dataset.view];
      }
      toggleSidebar(false);
    });
  });
});

// ============================================================
// TOMBOL HAPUS DRAF (OTOMATIS DISISIPKAN KE PANEL DETAIL)
// ============================================================
document.addEventListener("DOMContentLoaded", () => {
  const detailPane = document.getElementById("detailPane");
  if (!detailPane) return;

  function getActiveDraftId() {
    const activeBtn = document.querySelector("#draftList button.border-indigo-500");
    if (activeBtn) {
      const id = activeBtn.dataset.itemId || activeBtn.dataset.id;
      if (id) return id;
    }
    const sourceLink = detailPane.querySelector('a[href^="http"]');
    return sourceLink ? sourceLink.getAttribute("href") : null;
  }

  function injectDeleteButton() {
    if (detailPane.querySelector("#btnDeleteDraft")) return;

    const statusSelect = detailPane.querySelector("select");
    if (!statusSelect || !statusSelect.parentElement) return;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = "btnDeleteDraft";
    btn.textContent = "Hapus Draf";
    btn.className =
      "px-3 py-1.5 rounded-lg text-xs font-medium bg-rose-600/15 hover:bg-rose-600 " +
      "text-rose-400 hover:text-white border border-rose-500/30 transition cursor-pointer";

    btn.addEventListener("click", async () => {
      const draftId = getActiveDraftId();
      if (!draftId) {
        alert("ID draf tidak ditemukan.");
        return;
      }

      const titleEl = detailPane.querySelector("h2, h3");
      const titleText = titleEl ? titleEl.textContent.trim() : draftId;
      if (!confirm(`Hapus draf "${titleText}" secara permanen?`)) return;

      btn.disabled = true;
      btn.textContent = "Menghapus...";
      try {
        const res = await fetch("/api/drafts/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ id: draftId }),
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || "Gagal menghapus draf");
        }

        detailPane.innerHTML = `
          <div class="p-12 text-center text-slate-400 text-sm m-auto space-y-2">
            <p class="font-medium text-slate-300">Draf berhasil dihapus</p>
            <p class="text-xs text-slate-500">Pilih berita lain di panel kiri.</p>
          </div>`;

        const refreshBtn = document.getElementById("refreshBtn");
        if (refreshBtn) refreshBtn.click();
      } catch (err) {
        btn.disabled = false;
        btn.textContent = "Hapus Draf";
        alert(err.message || "Terjadi kesalahan saat menghapus draf.");
      }
    });

    statusSelect.parentElement.appendChild(btn);
  }

  const observer = new MutationObserver(() => injectDeleteButton());
  observer.observe(detailPane, { childList: true, subtree: true });
});