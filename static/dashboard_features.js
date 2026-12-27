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

// ============================================================
// INIT_BYOK_SETTINGS_PAGE_V2
// ============================================================
document.addEventListener("DOMContentLoaded", () => {
  const PRESETS = {
    gemini: { baseUrl: "https://generativelanguage.googleapis.com/v1beta/openai/", model: "gemini-2.5-flash" },
    openai: { baseUrl: "https://api.openai.com/v1", model: "gpt-4o-mini" },
    groq: { baseUrl: "https://api.groq.com/openai/v1", model: "llama-3.3-70b-versatile" },
    openrouter: { baseUrl: "https://openrouter.ai/api/v1", model: "google/gemini-2.5-flash" },
    deepseek: { baseUrl: "https://api.deepseek.com/v1", model: "deepseek-chat" },
    ollama: { baseUrl: "http://localhost:11434/v1", model: "llama3.2" },
    custom: { baseUrl: "", model: "" },
  };

  const providerEl = document.getElementById("byokProvider");
  const modelEl = document.getElementById("byokModel");
  const baseUrlEl = document.getElementById("byokBaseUrl");
  const keyEl = document.getElementById("byokApiKey");
  const maskInfoEl = document.getElementById("byokCurrentMask");
  const badgeEl = document.getElementById("byokStatusBadge");
  const feedbackEl = document.getElementById("byokFeedback");
  const toggleBtn = document.getElementById("byokToggleMask");
  const formEl = document.getElementById("byokForm");
  const testBtn = document.getElementById("byokTestBtn");
  const settingsBtn = document.getElementById("navSettingsBtn");

  if (!providerEl || !formEl) return;

  let cachedKeys = {};

  function updateProviderUI(applyPreset = false) {
    const p = providerEl.value;
    const preset = PRESETS[p] || PRESETS.custom;
    if (applyPreset) {
      if (baseUrlEl) baseUrlEl.value = preset.baseUrl;
      if (modelEl) modelEl.placeholder = preset.model ? `Contoh: ${preset.model}` : "Nama model...";
    }
    if (keyEl) {
      keyEl.placeholder = p === "ollama"
        ? "Opsional untuk Ollama lokal (boleh dikosongkan)"
        : "Masukkan API Key baru...";
    }
    const info = cachedKeys[p];
    if (p === "ollama") {
      if (maskInfoEl) maskInfoEl.textContent = "Ollama berjalan lokal (tidak butuh API Key).";
      if (badgeEl) {
        badgeEl.textContent = "Lokal (Ollama)";
        badgeEl.className = "px-2.5 py-1 rounded-lg text-xs font-medium bg-emerald-500/15 text-emerald-300 border border-emerald-500/30";
      }
      return;
    }
    if (info && info.configured) {
      if (maskInfoEl) maskInfoEl.textContent = `Key tersimpan (${p.toUpperCase()}): ${info.masked}`;
      if (badgeEl) {
        badgeEl.textContent = "BYOK Aktif";
        badgeEl.className = "px-2.5 py-1 rounded-lg text-xs font-medium bg-emerald-500/15 text-emerald-300 border border-emerald-500/30";
      }
    } else {
      if (maskInfoEl) maskInfoEl.textContent = `Key tersimpan (${p.toUpperCase()}): Belum diatur`;
      if (badgeEl) {
        badgeEl.textContent = "Belum Diatur";
        badgeEl.className = "px-2.5 py-1 rounded-lg text-xs font-medium bg-amber-500/15 text-amber-300 border border-amber-500/30";
      }
    }
  }

  async function loadByokSettingsV2() {
    try {
      const res = await fetch("/api/settings/byok");
      if (!res.ok) return;
      const data = await res.json();
      cachedKeys = data.keys || {};
      if (data.provider) providerEl.value = data.provider;
      if (modelEl) modelEl.value = data.model || "";
      if (baseUrlEl) baseUrlEl.value = data.base_url || (PRESETS[providerEl.value]?.baseUrl || "");
      updateProviderUI(false);
    } catch (_) {}
  }

  providerEl.addEventListener("change", () => updateProviderUI(true));
  if (settingsBtn) settingsBtn.addEventListener("click", loadByokSettingsV2);

  if (toggleBtn && keyEl) {
    toggleBtn.addEventListener("click", () => {
      const isPwd = keyEl.type === "password";
      keyEl.type = isPwd ? "text" : "password";
      toggleBtn.textContent = isPwd ? "Sembunyikan" : "Lihat";
    });
  }

  formEl.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (feedbackEl) {
      feedbackEl.textContent = "Menyimpan...";
      feedbackEl.className = "text-xs text-slate-400";
    }
    try {
      const res = await fetch("/api/settings/byok", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          provider: providerEl.value,
          api_key: keyEl.value,
          model: modelEl.value,
          base_url: baseUrlEl ? baseUrlEl.value : "",
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Gagal menyimpan.");
      cachedKeys = data.keys || {};
      keyEl.value = "";
      updateProviderUI(false);
      if (feedbackEl) {
        feedbackEl.textContent = "Pengaturan berhasil disimpan ke .env!";
        feedbackEl.className = "text-xs text-emerald-400";
      }
    } catch (err) {
      if (feedbackEl) {
        feedbackEl.textContent = err.message;
        feedbackEl.className = "text-xs text-rose-400";
      }
    }
  });

  if (testBtn) {
    testBtn.addEventListener("click", async () => {
      testBtn.disabled = true;
      if (feedbackEl) {
        feedbackEl.textContent = "Menguji koneksi API...";
        feedbackEl.className = "text-xs text-slate-400";
      }
      try {
        const res = await fetch("/api/settings/byok/test", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            provider: providerEl.value,
            api_key: keyEl.value,
            model: modelEl.value,
            base_url: baseUrlEl ? baseUrlEl.value : "",
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Tes koneksi gagal.");
        if (feedbackEl) {
          feedbackEl.textContent = data.message || "Koneksi valid!";
          feedbackEl.className = "text-xs text-emerald-400";
        }
      } catch (err) {
        if (feedbackEl) {
          feedbackEl.textContent = err.message;
          feedbackEl.className = "text-xs text-rose-400";
        }
      } finally {
        testBtn.disabled = false;
      }
    });
  }

  loadByokSettingsV2();
});
// END_INIT_BYOK_SETTINGS_PAGE_V2
// ============================================================
// FIX_BYOK_TAB_VISIBILITY
// ============================================================
window.addEventListener("load", () => {
  const settingsBtn = document.getElementById("navSettingsBtn");
  const settingsView = document.getElementById("view-settings");
  const navContainer = document.getElementById("mainNavTabs");
  if (!settingsBtn || !settingsView) return;

  // Kloning tombol agar listener lama yang bentrok terlepas
  const cleanBtn = settingsBtn.cloneNode(true);
  settingsBtn.parentNode.replaceChild(cleanBtn, settingsBtn);

  cleanBtn.addEventListener("click", (e) => {
    e.preventDefault();
    e.stopImmediatePropagation();

    ["view-drafts", "view-analytics", "view-video"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) {
        el.classList.add("hidden");
        el.style.display = "none";
      }
    });

    const filterBar = document.getElementById("draftFilterBar");
    if (filterBar) filterBar.classList.add("hidden");

    settingsView.classList.remove("hidden");
    settingsView.style.display = "block";

    if (navContainer) {
      navContainer.querySelectorAll("button").forEach((b) => {
        if (b === cleanBtn) {
          b.classList.add("bg-indigo-600", "text-white");
          b.classList.remove("text-slate-300");
        } else {
          b.classList.remove("bg-indigo-600", "text-white");
          b.classList.add("text-slate-300");
        }
      });
    }
  });

  // Saat tombol tab lain diklik, pastikan #view-settings disembunyikan dan tab lain bisa tampil lagi
  if (navContainer) {
    navContainer.querySelectorAll("button").forEach((b) => {
      if (b !== cleanBtn) {
        b.addEventListener("click", () => {
          settingsView.classList.add("hidden");
          settingsView.style.display = "none";
          ["view-drafts", "view-analytics", "view-video"].forEach((id) => {
            const el = document.getElementById(id);
            if (el) el.style.display = "";
          });
        });
      }
    });
  }
});


// ============================================================
// INIT_CREATOR_PROFILE
// ============================================================
document.addEventListener("DOMContentLoaded", () => {
  const formEl = document.getElementById("creatorProfileForm");
  const brandEl = document.getElementById("profileBrandName");
  const nicheEl = document.getElementById("profileNiche");
  const toneEl = document.getElementById("profileTone");
  const ctaEl = document.getElementById("profileCta");
  const feedbackEl = document.getElementById("profileFeedback");
  const settingsBtn = document.getElementById("navSettingsBtn");

  if (!formEl) return;

  async function loadCreatorProfile() {
    try {
      const res = await fetch("/api/settings/profile");
      if (!res.ok) return;
      const data = await res.json();
      if (brandEl) brandEl.value = data.brand_name || "";
      if (nicheEl) nicheEl.value = data.niche || "";
      if (toneEl && data.tone) toneEl.value = data.tone;
      if (ctaEl) ctaEl.value = data.cta || "";
    } catch (_) {}
  }

  if (settingsBtn) settingsBtn.addEventListener("click", loadCreatorProfile);

  formEl.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (feedbackEl) {
      feedbackEl.textContent = "Menyimpan profil...";
      feedbackEl.className = "text-xs text-slate-400";
    }
    try {
      const res = await fetch("/api/settings/profile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          brand_name: brandEl ? brandEl.value : "",
          niche: nicheEl ? nicheEl.value : "",
          tone: toneEl ? toneEl.value : "Kasual & Ramah",
          cta: ctaEl ? ctaEl.value : "",
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Gagal menyimpan profil.");
      if (feedbackEl) {
        feedbackEl.textContent = "Profil kreator disimpan ke creator_profile.json!";
        feedbackEl.className = "text-xs text-emerald-400";
      }
    } catch (err) {
      if (feedbackEl) {
        feedbackEl.textContent = err.message;
        feedbackEl.className = "text-xs text-rose-400";
      }
    }
  });

  loadCreatorProfile();
});


// ============================================================
// FORCE_REMOVE_UPGRADE_PRO_UI
// ============================================================
(function () {
  function purgeUpgradeElements() {
    document.querySelectorAll("button, a").forEach((el) => {
      if (el.closest("#view-settings") || el.closest("#detailPane")) return;
      const txt = (el.textContent || "").trim();
      if (/upgrade|paket\s*pro|ke\s*pro/i.test(txt) && txt.length < 50) {
        el.remove();
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    purgeUpgradeElements();
    const obs = new MutationObserver(purgeUpgradeElements);
    obs.observe(document.body, { childList: true, subtree: true });
  });
})();


// ============================================================
// FORCE_REMOVE_FREE_QUOTA_CARD
// ============================================================
(function () {
  function purgeQuotaCard() {
    document.querySelectorAll("div, span, p, button, a").forEach((el) => {
      if (el.closest("#view-settings") || el.closest("#detailPane")) return;
      const txt = (el.textContent || "").trim();
      const isQuotaText =
        /Free\s*[·•|]\s*Publish/i.test(txt) ||
        (/Publish\s*\d+\/\d+/i.test(txt) && /Video\s*\d+\/\d+/i.test(txt));

      if (isQuotaText && txt.length < 80) {
        // Pastikan hanya menghapus elemen kartu/badge-nya, bukan seluruh sidebar
        const hasChildQuota = Array.from(el.children).some((child) =>
          /Publish\s*\d+\/\d+|Free\s*[·•|]/i.test((child.textContent || "").trim())
        );
        if (!hasChildQuota) {
          el.remove();
        }
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    purgeQuotaCard();
    const obs = new MutationObserver(purgeQuotaCard);
    obs.observe(document.body, { childList: true, subtree: true });
  });
})();


// ============================================================
// INIT_SIDEBAR_COLLAPSE (MINIMIZE / EXPAND SIDEBAR KIRI)
// ============================================================
document.addEventListener("DOMContentLoaded", () => {
  const nav = document.getElementById("mainNavTabs");
  if (!nav) return;

  const sidebar = nav.closest("aside") || nav.parentElement;
  if (!sidebar || document.getElementById("sidebarToggleBtn")) return;

  sidebar.classList.add("ak-sidebar");

  // Buat baris tombol minimize/expand di paling atas sidebar
  const toggleWrap = document.createElement("div");
  toggleWrap.id = "akSidebarToggleWrap";
  toggleWrap.className = "flex items-center justify-between gap-2 pb-2 mb-2 border-b border-slate-800/80";
  toggleWrap.innerHTML = `
    <span class="ak-hide-on-collapse text-[11px] font-semibold uppercase tracking-wider text-slate-400">
      Menu
    </span>
    <button
      type="button"
      id="sidebarToggleBtn"
      title="Minimize / Perluas Sidebar"
      class="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition cursor-pointer"
    >
      <svg class="w-4 h-4 transition-transform duration-200" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <polyline points="15 18 9 12 15 6"></polyline>
      </svg>
    </button>
  `;
  sidebar.prepend(toggleWrap);

  // Tandai elemen selain navigasi agar ikut disembunyikan saat minimize
  Array.from(sidebar.children).forEach((child) => {
    if (child === toggleWrap) return;
    if (child === nav || child.contains(nav)) {
      if (child !== nav) {
        Array.from(child.children).forEach((sub) => {
          if (sub !== nav && !sub.contains(nav)) {
            sub.classList.add("ak-hide-on-collapse");
          }
        });
      }
      return;
    }
    child.classList.add("ak-hide-on-collapse");
  });

  // Pasang tooltip pada setiap tombol nav agar jelas saat mode ikon saja
  nav.querySelectorAll("button").forEach((btn) => {
    const label = (btn.textContent || "").trim();
    if (label && !btn.getAttribute("title")) {
      btn.setAttribute("title", label);
    }
  });

  const STORAGE_KEY = "autokreator_sidebar_collapsed";
  const toggleBtn = document.getElementById("sidebarToggleBtn");

  function applyState(collapsed) {
    sidebar.classList.toggle("ak-sidebar-collapsed", collapsed);
    if (toggleBtn) {
      toggleBtn.setAttribute(
        "title",
        collapsed ? "Perluas Menu Sidebar" : "Minimize Menu Sidebar"
      );
    }
  }

  // Pulihkan status terakhir dari localStorage
  const saved = localStorage.getItem(STORAGE_KEY) === "1";
  applyState(saved);

  if (toggleBtn) {
    toggleBtn.addEventListener("click", () => {
      const next = !sidebar.classList.contains("ak-sidebar-collapsed");
      applyState(next);
      localStorage.setItem(STORAGE_KEY, next ? "1" : "0");
    });
  }
});


// ============================================================
// INIT_STUDIO_AI_PAGE (PIPELINE RUNNER & GENERATOR MANUAL)
// ============================================================
window.addEventListener("load", () => {
  const studioBtn = document.getElementById("navStudioBtn");
  const studioView = document.getElementById("view-studio");
  const navContainer = document.getElementById("mainNavTabs");
  const ALL_VIEWS = ["view-drafts", "view-analytics", "view-video", "view-settings", "view-studio"];

  if (!studioBtn || !studioView) return;

  // Pastikan tombol Studio AI punya listener bersih yang tidak bentrok
  const cleanStudioBtn = studioBtn.cloneNode(true);
  studioBtn.parentNode.replaceChild(cleanStudioBtn, studioBtn);

  cleanStudioBtn.addEventListener("click", (e) => {
    e.preventDefault();
    e.stopImmediatePropagation();

    ALL_VIEWS.forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      if (id === "view-studio") {
        el.classList.remove("hidden");
        el.style.display = "block";
      } else {
        el.classList.add("hidden");
        el.style.display = "none";
      }
    });

    const filterBar = document.getElementById("draftFilterBar");
    if (filterBar) filterBar.classList.add("hidden");

    if (navContainer) {
      navContainer.querySelectorAll("button").forEach((b) => {
        if (b === cleanStudioBtn) {
          b.classList.add("bg-indigo-600", "text-white");
          b.classList.remove("text-slate-300");
        } else {
          b.classList.remove("bg-indigo-600", "text-white");
          b.classList.add("text-slate-300");
        }
      });
    }
    pollPipelineStatus();
  });

  // Sembunyikan #view-studio saat tab lain diklik
  if (navContainer) {
    navContainer.querySelectorAll("button").forEach((b) => {
      if (b !== cleanStudioBtn) {
        b.addEventListener("click", () => {
          studioView.classList.add("hidden");
          studioView.style.display = "none";
          cleanStudioBtn.classList.remove("bg-indigo-600", "text-white");
          cleanStudioBtn.classList.add("text-slate-300");
        });
      }
    });
  }

  // --- 1. Pipeline Runner (main.py) ---
  const btnRun = document.getElementById("btnRunPipeline");
  const btnStop = document.getElementById("btnStopPipeline");
  const btnClear = document.getElementById("btnClearPipelineLog");
  const logBox = document.getElementById("pipelineLogBox");
  const badge = document.getElementById("pipelineStatusBadge");
  const meta = document.getElementById("pipelineMeta");
  let pollTimer = null;

  function renderPipelineBadge(status) {
    if (!badge) return;
    const map = {
      idle: ["Siap", "bg-slate-800 text-slate-300 border-slate-700"],
      running: ["Sedang Berjalan...", "bg-indigo-500/15 text-indigo-300 border-indigo-500/30"],
      completed: ["Selesai", "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"],
      error: ["Error", "bg-rose-500/15 text-rose-300 border-rose-500/30"],
      stopped: ["Dihentikan", "bg-amber-500/15 text-amber-300 border-amber-500/30"],
    };
    const [label, cls] = map[status] || map.idle;
    badge.textContent = label;
    badge.className = "px-2.5 py-1 rounded-lg text-xs font-medium border " + cls;
  }

  async function pollPipelineStatus() {
    try {
      const res = await fetch("/api/studio/pipeline-status");
      if (!res.ok) return;
      const data = await res.json();
      renderPipelineBadge(data.status);

      if (logBox && data.logs) {
        logBox.textContent = data.logs;
        logBox.scrollTop = logBox.scrollHeight;
      }
      if (meta) {
        meta.textContent = data.started_at
          ? `Mulai: ${data.started_at}${data.finished_at ? " · Selesai: " + data.finished_at : ""}`
          : "";
      }

      const isRunning = data.status === "running";
      if (btnRun) {
        btnRun.disabled = isRunning;
        btnRun.textContent = isRunning ? "Pipeline Berjalan..." : "Jalankan Pipeline Sekarang";
      }
      if (btnStop) btnStop.classList.toggle("hidden", !isRunning);

      if (isRunning && !pollTimer) {
        pollTimer = setInterval(pollPipelineStatus, 2000);
      } else if (!isRunning && pollTimer) {
        clearInterval(pollTimer);
        pollTimer = null;
        if (data.status === "completed") {
          const refreshBtn = document.getElementById("refreshBtn");
          if (refreshBtn) refreshBtn.click();
        }
      }
    } catch (_) {}
  }

  if (btnRun) {
    btnRun.addEventListener("click", async () => {
      try {
        const res = await fetch("/api/studio/run-pipeline", { method: "POST" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Gagal memulai pipeline.");
        pollPipelineStatus();
      } catch (err) {
        alert(err.message);
      }
    });
  }

  if (btnStop) {
    btnStop.addEventListener("click", async () => {
      await fetch("/api/studio/stop-pipeline", { method: "POST" });
      pollPipelineStatus();
    });
  }

  if (btnClear && logBox) {
    btnClear.addEventListener("click", () => {
      logBox.textContent = "Log dibersihkan.";
    });
  }

  // --- 2. Generator Konten Manual ---
  const manualForm = document.getElementById("manualGenForm");
  const topicInput = document.getElementById("manualTopicInput");
  const notesInput = document.getElementById("manualNotesInput");
  const genBtn = document.getElementById("btnManualGenerate");
  const genFeedback = document.getElementById("manualGenFeedback");
  const previewBox = document.getElementById("manualGenPreview");
  const btnGoToDrafts = document.getElementById("btnGoToDrafts");

  if (manualForm) {
    manualForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (genBtn) {
        genBtn.disabled = true;
        genBtn.textContent = "Membuat Draf...";
      }
      if (genFeedback) {
        genFeedback.textContent = "Menghubungi LLM BYOK & menyusun konten 4 platform...";
        genFeedback.className = "text-xs text-slate-400";
      }

      try {
        const res = await fetch("/api/studio/generate-manual", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            topic_or_url: topicInput ? topicInput.value : "",
            notes: notesInput ? notesInput.value : "",
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Gagal membuat draf.");

        const d = data.draft || {};
        if (previewBox) previewBox.classList.remove("hidden");
        const setPre = (id, txt) => {
          const el = document.getElementById(id);
          if (el) el.textContent = txt || "-";
        };
        setPre("manualPreviewTitle", d.title);
        setPre("prevYoutube", d.youtube);
        setPre("prevTiktok", d.tiktok);
        setPre("prevInstagram", d.instagram);
        setPre("prevFacebook", d.facebook);

        if (genFeedback) {
          genFeedback.textContent = `Berhasil disimpan ke ${data.saved_to}!`;
          genFeedback.className = "text-xs text-emerald-400";
        }
        const refreshBtn = document.getElementById("refreshBtn");
        if (refreshBtn) refreshBtn.click();
      } catch (err) {
        if (genFeedback) {
          genFeedback.textContent = err.message;
          genFeedback.className = "text-xs text-rose-400";
        }
      } finally {
        if (genBtn) {
          genBtn.disabled = false;
          genBtn.textContent = "Buat Draf Sekarang";
        }
      }
    });
  }

  if (btnGoToDrafts) {
    btnGoToDrafts.addEventListener("click", () => {
      const draftsBtn = navContainer?.querySelector("button");
      if (draftsBtn) draftsBtn.click();
    });
  }
});


// ============================================================
// INIT_RSS_MANAGER_PAGE (KELOLA rss_feeds.json)
// ============================================================
window.addEventListener("load", () => {
  const rssBtn = document.getElementById("navRssBtn");
  const rssView = document.getElementById("view-rss");
  const navContainer = document.getElementById("mainNavTabs");
  const ALL_VIEWS = [
    "view-drafts",
    "view-analytics",
    "view-video",
    "view-settings",
    "view-studio",
    "view-rss",
  ];

  if (!rssBtn || !rssView) return;

  const cleanRssBtn = rssBtn.cloneNode(true);
  rssBtn.parentNode.replaceChild(cleanRssBtn, rssBtn);

  cleanRssBtn.addEventListener("click", (e) => {
    e.preventDefault();
    e.stopImmediatePropagation();

    ALL_VIEWS.forEach((id) => {
      const el = document.getElementById(id);
      if (!el) return;
      if (id === "view-rss") {
        el.classList.remove("hidden");
        el.style.display = "block";
      } else {
        el.classList.add("hidden");
        el.style.display = "none";
      }
    });

    const filterBar = document.getElementById("draftFilterBar");
    if (filterBar) filterBar.classList.add("hidden");

    if (navContainer) {
      navContainer.querySelectorAll("button").forEach((b) => {
        if (b === cleanRssBtn) {
          b.classList.add("bg-indigo-600", "text-white");
          b.classList.remove("text-slate-300");
        } else {
          b.classList.remove("bg-indigo-600", "text-white");
          b.classList.add("text-slate-300");
        }
      });
    }
    loadRssFeeds();
  });

  if (navContainer) {
    navContainer.querySelectorAll("button").forEach((b) => {
      if (b !== cleanRssBtn) {
        b.addEventListener("click", () => {
          rssView.classList.add("hidden");
          rssView.style.display = "none";
          cleanRssBtn.classList.remove("bg-indigo-600", "text-white");
          cleanRssBtn.classList.add("text-slate-300");
        });
      }
    });
  }

  const formEl = document.getElementById("rssAddForm");
  const nameEl = document.getElementById("rssNameInput");
  const urlEl = document.getElementById("rssUrlInput");
  const listEl = document.getElementById("rssFeedList");
  const badgeEl = document.getElementById("rssCountBadge");
  const feedbackEl = document.getElementById("rssFeedback");

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderFeeds(feeds) {
    if (!listEl) return;
    const activeCount = feeds.filter((f) => f.enabled !== false).length;
    if (badgeEl) badgeEl.textContent = `${activeCount} / ${feeds.length} Aktif`;

    if (!feeds.length) {
      listEl.innerHTML =
        '<p class="text-xs text-slate-400 py-5 text-center">Belum ada sumber RSS. Tambahkan URL feed di form atas.</p>';
      return;
    }

    listEl.innerHTML = feeds
      .map((f, idx) => {
        const enabled = f.enabled !== false;
        const statusCls = enabled
          ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
          : "bg-slate-800 text-slate-400 border-slate-700";
        const toggleLabel = enabled ? "Aktif" : "Nonaktif";
        return `
          <div class="py-3 flex flex-wrap items-center justify-between gap-3">
            <div class="min-w-0 flex-1">
              <div class="text-sm font-semibold text-white truncate">${escapeHtml(f.name)}</div>
              <div class="text-xs text-slate-400 truncate">${escapeHtml(f.url)}</div>
            </div>
            <div class="flex items-center gap-2 shrink-0">
              <button type="button" data-rss-toggle="${idx}" class="px-2.5 py-1 rounded-lg text-xs font-medium border transition cursor-pointer ${statusCls}">
                ${toggleLabel}
              </button>
              <button type="button" data-rss-del="${idx}" class="px-2.5 py-1 rounded-lg text-xs font-medium bg-rose-600/15 hover:bg-rose-600 text-rose-400 hover:text-white border border-rose-500/30 transition cursor-pointer">
                Hapus
              </button>
            </div>
          </div>
        `;
      })
      .join("");

    listEl.querySelectorAll("[data-rss-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const idx = btn.getAttribute("data-rss-toggle");
        const res = await fetch(`/api/rss/feeds/${idx}/toggle`, { method: "POST" });
        if (res.ok) {
          const data = await res.json();
          renderFeeds(data.feeds || []);
        }
      });
    });

    listEl.querySelectorAll("[data-rss-del]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const idx = btn.getAttribute("data-rss-del");
        if (!confirm("Hapus sumber RSS ini dari daftar?")) return;
        const res = await fetch(`/api/rss/feeds/${idx}`, { method: "DELETE" });
        if (res.ok) {
          const data = await res.json();
          renderFeeds(data.feeds || []);
        }
      });
    });
  }

  async function loadRssFeeds() {
    try {
      const res = await fetch("/api/rss/feeds");
      if (!res.ok) return;
      const data = await res.json();
      renderFeeds(data.feeds || []);
    } catch (_) {}
  }

  if (formEl) {
    formEl.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (feedbackEl) {
        feedbackEl.textContent = "Menambahkan feed...";
        feedbackEl.className = "text-xs text-slate-400";
      }
      try {
        const res = await fetch("/api/rss/feeds", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: nameEl ? nameEl.value : "",
            url: urlEl ? urlEl.value : "",
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Gagal menambahkan RSS.");
        if (nameEl) nameEl.value = "";
        if (urlEl) urlEl.value = "";
        renderFeeds(data.feeds || []);
        if (feedbackEl) {
          feedbackEl.textContent = "Sumber RSS berhasil ditambahkan ke rss_feeds.json!";
          feedbackEl.className = "text-xs text-emerald-400";
        }
      } catch (err) {
        if (feedbackEl) {
          feedbackEl.textContent = err.message;
          feedbackEl.className = "text-xs text-rose-400";
        }
      }
    });
  }
});


// ============================================================
// INIT_INLINE_DRAFT_EDITOR (EDIT TEKS DRAF LANGSUNG DI DETAIL)
// ============================================================
window.addEventListener("load", () => {
  const detailPane = document.getElementById("detailPane");
  if (!detailPane) return;

  let cachedDrafts = [];

  async function fetchAllDraftsCache() {
    try {
      const res = await fetch("/api/drafts");
      if (!res.ok) return [];
      const data = await res.json();
      if (Array.isArray(data)) {
        cachedDrafts = data;
      } else if (Array.isArray(data.items)) {
        cachedDrafts = data.items;
      } else if (Array.isArray(data.drafts)) {
        cachedDrafts = data.drafts;
      }
    } catch (_) {}
    return cachedDrafts;
  }

  function findActiveDraft() {
    const heading = detailPane.querySelector("h1, h2, h3");
    const visibleTitle = heading ? (heading.textContent || "").trim() : "";
    const linkEl = detailPane.querySelector('a[href^="http"]');
    const visibleUrl = linkEl ? (linkEl.getAttribute("href") || "").trim() : "";

    return (
      cachedDrafts.find((d) => {
        const dUrl = (d.link || d.url || d.id || "").trim();
        const dTitle = (d.title || "").trim();
        if (visibleUrl && dUrl && dUrl === visibleUrl) return true;
        if (visibleTitle && dTitle && dTitle === visibleTitle) return true;
        return false;
      }) || null
    );
  }

  function getPlatformText(draft, key) {
    if (!draft) return "";
    if (typeof draft[key] === "string") return draft[key];
    if (draft.platforms && typeof draft.platforms[key] === "string") {
      return draft.platforms[key];
    }
    return "";
  }

  function openInlineEditor(draft) {
    const existing = document.getElementById("akInlineEditBox");
    if (existing) existing.remove();

    const box = document.createElement("div");
    box.id = "akInlineEditBox";
    box.className =
      "mb-5 p-4 sm:p-5 rounded-2xl bg-slate-900 border border-indigo-500/40 space-y-4";

    box.innerHTML = `
      <div class="flex items-center justify-between gap-2 border-b border-slate-800 pb-3">
        <div>
          <h3 class="text-sm font-bold text-white">Edit Draf Inline</h3>
          <p class="text-[11px] text-slate-400">Perubahan akan langsung disimpan ke file konten_sosmed.json.</p>
        </div>
        <button type="button" id="akCancelInlineEdit" class="px-2.5 py-1 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 cursor-pointer">
          Batal
        </button>
      </div>

      <form id="akInlineEditForm" class="space-y-3">
        <div class="space-y-1">
          <label class="block text-xs font-medium text-slate-300">Judul Draf</label>
          <input id="akEditTitle" type="text" class="w-full rounded-xl px-3 py-2 text-sm border" />
        </div>

        <div class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div class="space-y-1">
            <label class="block text-xs font-medium text-rose-400">YouTube</label>
            <textarea id="akEditYoutube" rows="5" class="w-full rounded-xl px-3 py-2 text-xs border leading-relaxed"></textarea>
          </div>
          <div class="space-y-1">
            <label class="block text-xs font-medium text-cyan-400">TikTok</label>
            <textarea id="akEditTiktok" rows="5" class="w-full rounded-xl px-3 py-2 text-xs border leading-relaxed"></textarea>
          </div>
          <div class="space-y-1">
            <label class="block text-xs font-medium text-pink-400">Instagram</label>
            <textarea id="akEditInstagram" rows="5" class="w-full rounded-xl px-3 py-2 text-xs border leading-relaxed"></textarea>
          </div>
          <div class="space-y-1">
            <label class="block text-xs font-medium text-blue-400">Facebook</label>
            <textarea id="akEditFacebook" rows="5" class="w-full rounded-xl px-3 py-2 text-xs border leading-relaxed"></textarea>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2.5 pt-1">
          <button type="submit" id="akSaveInlineEdit" class="px-4 py-2 rounded-xl text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white transition cursor-pointer">
            Simpan Perubahan
          </button>
          <span id="akInlineEditFeedback" class="text-xs text-slate-400"></span>
        </div>
      </form>
    `;

    detailPane.prepend(box);

    document.getElementById("akEditTitle").value = draft.title || "";
    document.getElementById("akEditYoutube").value = getPlatformText(draft, "youtube");
    document.getElementById("akEditTiktok").value = getPlatformText(draft, "tiktok");
    document.getElementById("akEditInstagram").value = getPlatformText(draft, "instagram");
    document.getElementById("akEditFacebook").value = getPlatformText(draft, "facebook");

    document.getElementById("akCancelInlineEdit").addEventListener("click", () => {
      box.remove();
    });

    document.getElementById("akInlineEditForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const saveBtn = document.getElementById("akSaveInlineEdit");
      const fb = document.getElementById("akInlineEditFeedback");
      if (saveBtn) saveBtn.disabled = true;
      if (fb) {
        fb.textContent = "Menyimpan perubahan...";
        fb.className = "text-xs text-slate-400";
      }

      try {
        const res = await fetch("/api/drafts/update", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            draft_id: draft.id || draft.link || draft.url || "",
            original_title: draft.title || "",
            date: draft.date || "",
            title: document.getElementById("akEditTitle").value,
            youtube: document.getElementById("akEditYoutube").value,
            tiktok: document.getElementById("akEditTiktok").value,
            instagram: document.getElementById("akEditInstagram").value,
            facebook: document.getElementById("akEditFacebook").value,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Gagal menyimpan perubahan.");

        if (fb) {
          fb.textContent = "Tersimpan ke JSON!";
          fb.className = "text-xs text-emerald-400";
        }
        await fetchAllDraftsCache();
        setTimeout(() => {
          box.remove();
          const refreshBtn = document.getElementById("refreshBtn");
          if (refreshBtn) refreshBtn.click();
        }, 600);
      } catch (err) {
        if (fb) {
          fb.textContent = err.message;
          fb.className = "text-xs text-rose-400";
        }
      } finally {
        if (saveBtn) saveBtn.disabled = false;
      }
    });
  }

  function injectEditButton() {
    if (document.getElementById("akOpenInlineEditBtn")) return;
    if (!detailPane.querySelector("h1, h2, h3")) return;

    const bar = document.createElement("div");
    bar.className = "flex justify-end mb-2";
    bar.innerHTML = `
      <button type="button" id="akOpenInlineEditBtn" class="px-3 py-1.5 rounded-xl text-xs font-semibold bg-indigo-600/20 hover:bg-indigo-600 text-indigo-300 hover:text-white border border-indigo-500/30 transition cursor-pointer">
        Edit Draf Inline
      </button>
    `;
    detailPane.prepend(bar);

    document.getElementById("akOpenInlineEditBtn").addEventListener("click", async () => {
      await fetchAllDraftsCache();
      const draft = findActiveDraft();
      if (!draft) {
        alert("Draf aktif tidak ditemukan. Coba klik ulang draf dari daftar sebelah kiri.");
        return;
      }
      openInlineEditor(draft);
    });
  }

  fetchAllDraftsCache();
  injectEditButton();

  const observer = new MutationObserver(() => {
    injectEditButton();
  });
  observer.observe(detailPane, { childList: true, subtree: false });
});
