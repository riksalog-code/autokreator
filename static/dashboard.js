const state = {
  items: [],
  filtered: [],
  selectedId: null,
  activeTab: "youtube",
  copyStore: new Map(),
  copySeq: 0,
};

const STATUS_BADGE = {
  "Draft": "bg-amber-500/15 text-amber-300 border-amber-500/30",
  "Review": "bg-sky-500/15 text-sky-300 border-sky-500/30",
  "Siap Posting": "bg-violet-500/15 text-violet-300 border-violet-500/30",
  "Published": "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
};

const TABS = [
  { id: "youtube", label: "YouTube" },
  { id: "tiktok", label: "TikTok" },
  { id: "instagram", label: "Instagram" },
  { id: "facebook", label: "Facebook" },
  { id: "brief", label: "Research Brief" },
];

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function registerCopy(text) {
  const id = `cp_${++state.copySeq}`;
  state.copyStore.set(id, String(text ?? ""));
  return id;
}

function formatHashtags(tags) {
  return (tags || [])
    .map(t => String(t || "").trim())
    .filter(Boolean)
    .map(t => (t.startsWith("#") ? t : `#${t}`))
    .join(" ");
}

function formatSlides(slides) {
  return (slides || []).map((s, idx) => {
    const clean = String(s || "").trim();
    return clean.toLowerCase().startsWith("slide") ? clean : `Slide ${idx + 1}: ${clean}`;
  });
}

let toastTimer = null;
function showToast(message, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = message;
  el.className = `fixed bottom-5 right-5 z-50 px-4 py-2.5 rounded-xl text-white text-sm font-medium shadow-xl transition-opacity duration-200 ${
    isError ? "bg-rose-600" : "bg-emerald-600"
  } opacity-100`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.classList.remove("opacity-100");
    el.classList.add("opacity-0", "pointer-events-none");
  }, 2200);
}

async function copyToClipboard(text, btn) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    if (btn) {
      const original = btn.dataset.origLabel || btn.textContent;
      btn.dataset.origLabel = original;
      btn.textContent = "Tersalin ✓";
      btn.classList.add("bg-emerald-600", "text-white", "border-emerald-500");
      setTimeout(() => {
        btn.textContent = original;
        btn.classList.remove("bg-emerald-600", "text-white", "border-emerald-500");
      }, 1400);
    }
    showToast("Berhasil disalin ke clipboard!");
  } catch (err) {
    showToast("Gagal menyalin teks.", true);
  }
}

function copyButtonHtml(text, label = "Salin", primary = false) {
  const cid = registerCopy(text);
  const cls = primary
    ? "px-3 py-1.5 rounded-lg text-xs font-medium bg-indigo-600 hover:bg-indigo-500 text-white border border-indigo-500 transition cursor-pointer"
    : "px-2.5 py-1 rounded-md text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition cursor-pointer";
  return `<button type="button" data-copy-id="${cid}" class="${cls}">${escapeHtml(label)}</button>`;
}

function sectionCard(title, bodyHtml, copyText, badgeText = "") {
  const badge = badgeText
    ? `<span class="text-[11px] px-2 py-0.5 rounded bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">${escapeHtml(badgeText)}</span>`
    : "";
  const btn = copyText ? copyButtonHtml(copyText, "Salin") : "";
  return `
    <div class="bg-slate-950/70 border border-slate-800 rounded-xl p-4 space-y-2.5">
      <div class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <h3 class="text-xs font-semibold uppercase tracking-wider text-slate-400">${escapeHtml(title)}</h3>
          ${badge}
        </div>
        ${btn}
      </div>
      <div class="text-sm text-slate-100 leading-relaxed whitespace-pre-line">${bodyHtml}</div>
    </div>
  `;
}

function renderImagePromptBlock(promptText, ratioLabel) {
  const clean = String(promptText || "").trim();
  if (!clean) {
    return `
      <div class="bg-slate-950/40 border border-dashed border-slate-800 rounded-xl p-4 text-xs text-slate-500">
        Prompt Visual (${escapeHtml(ratioLabel)}) belum tersedia pada draf lama ini.
      </div>
    `;
  }
  return `
    <div class="bg-gradient-to-br from-indigo-950/40 to-slate-950 border border-indigo-500/30 rounded-xl p-4 space-y-2.5">
      <div class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-2">
          <h3 class="text-xs font-semibold uppercase tracking-wider text-indigo-300">Prompt Visual (${escapeHtml(ratioLabel)})</h3>
          <span class="text-[11px] px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-200">Siap Generator Gambar</span>
        </div>
        ${copyButtonHtml(clean, "Salin Prompt Visual", true)}
      </div>
      <pre class="text-xs font-mono text-indigo-100 bg-slate-950/80 border border-slate-800 rounded-lg p-3 whitespace-pre-wrap leading-relaxed">${escapeHtml(clean)}</pre>
    </div>
  `;
}

function renderLinkedVideosSection(item) {
  const videos = item.videos || [];
  const headerHtml = `
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <h3 class="text-xs font-semibold uppercase tracking-wider text-emerald-300">Video Terhubung ke Draf Ini</h3>
        <span class="text-[11px] px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">${videos.length} video</span>
      </div>
      <button type="button" id="btnOpenVideoForDraft" class="px-3 py-1.5 rounded-lg text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white transition cursor-pointer">
        + Edit / Tambah Video untuk Draf Ini
      </button>
    </div>
  `;

  if (!videos.length) {
    return `
      <div class="bg-slate-950/50 border border-dashed border-slate-800 rounded-xl p-4 space-y-2">
        ${headerHtml}
        <p class="text-xs text-slate-400">Belum ada video terhubung. Klik tombol di atas untuk mengedit atau mengimpor video yang langsung tertaut ke berita ini.</p>
      </div>
    `;
  }

  const cards = videos.map(v => `
    <div class="bg-slate-900 border border-slate-800 rounded-xl p-3 space-y-2">
      <div class="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="min-w-0 flex-1">
          <span class="font-medium text-slate-100 truncate block">${escapeHtml(v.filename)}</span>
          <span class="text-[11px] text-slate-400">${v.aspect_ratio ? `Rasio ${escapeHtml(v.aspect_ratio)} · ` : ""}Tertaut ${escapeHtml(v.linked_at || "")}</span>
        </div>
        <div class="flex items-center gap-1.5">
          <a href="${escapeHtml(v.download_url)}" class="px-2.5 py-1 rounded-md text-xs bg-indigo-600 hover:bg-indigo-500 text-white font-medium">Unduh MP4</a>
          <button type="button" data-unlink-video="${escapeHtml(v.kind)}::${escapeHtml(v.filename)}" class="px-2.5 py-1 rounded-md text-xs bg-rose-500/15 hover:bg-rose-500/30 text-rose-300 cursor-pointer">Lepas</button>
        </div>
      </div>
      <video controls src="${escapeHtml(v.url)}" class="w-full max-h-64 rounded-lg bg-black border border-slate-800"></video>
    </div>
  `).join("");

  return `
    <div class="bg-slate-950/70 border border-emerald-500/30 rounded-xl p-4 space-y-3">
      ${headerHtml}
      <div class="space-y-3">${cards}</div>
    </div>
  `;
}

function renderTabContent(item) {
  const tab = state.activeTab;

  if (tab === "youtube") {
    const yt = item.youtube || {};
    const outlineArr = yt.outline_video || [];
    const outlineText = outlineArr.map((pt, i) => `${i + 1}. ${pt}`).join("\n");
    const tagsText = (yt.tags || []).join(", ");
    const fullText = [
      `JUDUL SEO:\n${yt.judul_seo || ""}`,
      `OUTLINE VIDEO:\n${outlineText}`,
      `DESKRIPSI:\n${yt.deskripsi || ""}`,
      `TAGS:\n${tagsText}`,
      yt.image_prompt ? `IMAGE PROMPT (16:9):\n${yt.image_prompt}` : "",
    ].filter(Boolean).join("\n\n");

    const outlineHtml = outlineArr.length
      ? `<ol class="list-decimal list-inside space-y-2">${outlineArr.map(pt => `<li>${escapeHtml(pt)}</li>`).join("")}</ol>`
      : `<span class="text-slate-500">-</span>`;

    return `
      <div class="flex justify-end">${copyButtonHtml(fullText, "Salin Semua Draf YouTube", true)}</div>
      ${sectionCard("Judul SEO", escapeHtml(yt.judul_seo || "-"), yt.judul_seo || "")}
      ${sectionCard("Outline Video", outlineHtml, outlineText)}
      ${sectionCard("Deskripsi", escapeHtml(yt.deskripsi || "-"), yt.deskripsi || "")}
      ${sectionCard("Tags", escapeHtml(tagsText || "-"), tagsText)}
      ${renderImagePromptBlock(yt.image_prompt, "Thumbnail 16:9")}
    `;
  }

  if (tab === "tiktok") {
    const tt = item.tiktok || {};
    const hashtags = formatHashtags(tt.hashtags);
    const fullScript = [tt.hook, tt.skrip, tt.cta].filter(Boolean).join("\n\n");
    const fullAll = [fullScript, hashtags].filter(Boolean).join("\n\n");

    return `
      <div class="flex flex-wrap justify-end gap-2">
        ${copyButtonHtml(fullScript, "Salin Skrip Bicara")}
        ${copyButtonHtml(fullAll, "Salin Semua TikTok", true)}
      </div>
      ${sectionCard("Hook (3 Detik Pertama)", `<strong class="text-base text-white">${escapeHtml(tt.hook || "-")}</strong>`, tt.hook || "")}
      ${sectionCard("Skrip Voiceover / Talking-Head", escapeHtml(tt.skrip || "-"), tt.skrip || "")}
      ${sectionCard("CTA", escapeHtml(tt.cta || "-"), tt.cta || "")}
      ${sectionCard("Hashtags", `<span class="text-sky-300">${escapeHtml(hashtags || "-")}</span>`, hashtags)}
    `;
  }

  if (tab === "instagram") {
    const ig = item.instagram || {};
    const slides = formatSlides(ig.slide_carousel);
    const slidesText = slides.join("\n");
    const hashtags = formatHashtags(ig.hashtags);
    const captionBundle = [ig.caption, ig.cta, hashtags].filter(Boolean).join("\n\n");

    const slidesHtml = slides.length
      ? `<ul class="space-y-2">${slides.map(s => `<li class="p-2.5 rounded-lg bg-slate-900 border border-slate-800">${escapeHtml(s)}</li>`).join("")}</ul>`
      : `<span class="text-slate-500">-</span>`;

    return `
      <div class="flex flex-wrap justify-end gap-2">
        ${copyButtonHtml(slidesText, "Salin Semua Slide")}
        ${copyButtonHtml(captionBundle, "Salin Caption + CTA + Hashtags", true)}
      </div>
      ${sectionCard("Slide Carousel", slidesHtml, slidesText, `${slides.length} slide`)}
      ${sectionCard("Caption", escapeHtml(ig.caption || "-"), ig.caption || "")}
      ${sectionCard("CTA", escapeHtml(ig.cta || "-"), ig.cta || "")}
      ${sectionCard("Hashtags", `<span class="text-sky-300">${escapeHtml(hashtags || "-")}</span>`, hashtags)}
      ${renderImagePromptBlock(ig.image_prompt, "Cover Carousel 4:5")}
    `;
  }

  if (tab === "facebook") {
    const fb = item.facebook || {};
    const readyPost = [fb.postingan, fb.pertanyaan_diskusi].filter(Boolean).join("\n\n");
    return `
      <div class="flex justify-end">${copyButtonHtml(readyPost, "Salin Siap Posting Facebook", true)}</div>
      ${sectionCard("Postingan", escapeHtml(fb.postingan || "-"), fb.postingan || "")}
      ${sectionCard("Pertanyaan Diskusi", escapeHtml(fb.pertanyaan_diskusi || "-"), fb.pertanyaan_diskusi || "")}
    `;
  }

  const b = item.research_brief || {};
  const fakta = b.fakta_kunci || [];
  const keywords = (b.kata_kunci_utama || []).join(", ");
  const faktaHtml = fakta.length
    ? `<ul class="list-disc list-inside space-y-1.5">${fakta.map(f => `<li>${escapeHtml(f)}</li>`).join("")}</ul>`
    : `<span class="text-slate-500">Tidak tercatat pada draf ini.</span>`;

  return `
    ${sectionCard("Inti Berita", escapeHtml(b.inti_berita || "-"), b.inti_berita || "")}
    ${sectionCard("Fakta Kunci", faktaHtml, fakta.map(f => `- ${f}`).join("\n"))}
    ${b.kenapa_ini_penting ? sectionCard("Kenapa Ini Penting", escapeHtml(b.kenapa_ini_penting), b.kenapa_ini_penting) : ""}
    ${b.angle_konten ? sectionCard("Angle Konten", escapeHtml(b.angle_konten), b.angle_konten) : ""}
    ${keywords ? sectionCard("Kata Kunci Utama", escapeHtml(keywords), keywords) : ""}
  `;
}

function renderDetail() {
  const pane = document.getElementById("detailPane");
  const item = state.filtered.find(x => x.id === state.selectedId);

  if (!item) {
    pane.innerHTML = `
      <div class="p-10 text-center text-slate-400 text-sm m-auto">
        Tidak ada draf yang cocok dengan filter saat ini.
      </div>
    `;
    return;
  }

  state.copyStore.clear();
  const statusBadgeCls = STATUS_BADGE[item.status] || STATUS_BADGE["Draft"];

  const tabsHtml = TABS.map(t => {
    const active = t.id === state.activeTab;
    const cls = active
      ? "px-3.5 py-2 text-xs font-semibold rounded-lg bg-indigo-600 text-white shadow cursor-pointer"
      : "px-3.5 py-2 text-xs font-medium rounded-lg text-slate-400 hover:text-slate-100 hover:bg-slate-800 transition cursor-pointer";
    return `<button type="button" data-tab="${t.id}" class="${cls}">${t.label}</button>`;
  }).join("");

  const statusOptions = ["Draft", "Review", "Siap Posting", "Published"]
    .map(s => `<option value="${s}">${s}</option>`)
    .join("");

  pane.innerHTML = `
    <div class="p-5 border-b border-slate-800 space-y-3 bg-slate-900">
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div class="space-y-1.5 flex-1 min-w-[240px]">
          <div class="flex flex-wrap items-center gap-2 text-xs">
            <span class="px-2 py-0.5 rounded-md bg-slate-800 text-slate-300 font-medium">${escapeHtml(item.date)}</span>
            <span class="px-2 py-0.5 rounded-md bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">${escapeHtml(item.source)}</span>
            <span class="px-2 py-0.5 rounded-md border ${statusBadgeCls}">${escapeHtml(item.status)}</span>
          </div>
          <h2 class="text-lg font-semibold text-white leading-snug">${escapeHtml(item.title)}</h2>
        </div>

        <div class="flex items-center gap-2">
          <select id="detailStatusSelect" class="bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs font-medium text-slate-100 focus:outline-none focus:border-indigo-500 cursor-pointer">
            ${statusOptions}
          </select>
          ${item.link ? `<a href="${escapeHtml(item.link)}" target="_blank" rel="noopener noreferrer" class="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition">Sumber ↗</a>` : ""}
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-1.5 pt-1" id="platformTabs">
        ${tabsHtml}
      </div>
    </div>

    <div class="p-5 overflow-y-auto space-y-4 flex-1" id="tabBody">
      ${renderLinkedVideosSection(item)}
      ${renderTabContent(item)}
    </div>
  `;

  const statusSelect = document.getElementById("detailStatusSelect");
  statusSelect.value = item.status;
  statusSelect.addEventListener("change", async (e) => {
    const prev = item.status;
    const ok = await updateItemStatus(item.id, e.target.value);
    if (!ok) {
      e.target.value = prev;
    }
  });

  document.querySelectorAll("#platformTabs button[data-tab]").forEach(btn => {
    btn.addEventListener("click", () => {
      state.activeTab = btn.dataset.tab;
      renderDetail();
    });
  });

  document.querySelectorAll("#tabBody button[data-copy-id]").forEach(btn => {
    btn.addEventListener("click", () => {
      const text = state.copyStore.get(btn.dataset.copyId) || "";
      copyToClipboard(text, btn);
    });
  });

  const openVideoBtn = document.getElementById("btnOpenVideoForDraft");
  if (openVideoBtn) {
    openVideoBtn.addEventListener("click", () => {
      if (typeof window.openVideoEditorForDraft === "function") {
        window.openVideoEditorForDraft(item);
      }
    });
  }

  document.querySelectorAll("#tabBody button[data-unlink-video]").forEach(btn => {
    btn.addEventListener("click", async () => {
      const [kind, filename] = btn.dataset.unlinkVideo.split("::");
      if (typeof window.unlinkDraftVideo === "function") {
        await window.unlinkDraftVideo(item.id, filename, kind);
      }
    });
  });
}

function renderList() {
  const listEl = document.getElementById("draftList");
  if (!state.filtered.length) {
    listEl.innerHTML = `
      <div class="p-6 text-center text-sm text-slate-400 bg-slate-900 rounded-xl border border-slate-800">
        Belum ada draf yang cocok.
      </div>
    `;
    return;
  }

  listEl.innerHTML = state.filtered.map(item => {
    const active = item.id === state.selectedId;
    const badgeCls = STATUS_BADGE[item.status] || STATUS_BADGE["Draft"];
    const cardCls = active
      ? "bg-slate-800/90 border-indigo-500 ring-1 ring-indigo-500/40"
      : "bg-slate-900 border-slate-800 hover:border-slate-700 hover:bg-slate-900/80";
    const snippet = (item.research_brief && item.research_brief.inti_berita) || "";
    const vidCount = (item.videos || []).length;
    const vidBadge = vidCount
      ? `<span class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">${vidCount} Video</span>`
      : "";

    return `
      <button type="button" data-item-id="${escapeHtml(item.id)}" class="w-full text-left p-3.5 rounded-xl border transition cursor-pointer space-y-1.5 ${cardCls}">
        <div class="flex items-center justify-between gap-2 text-[11px]">
          <span class="text-slate-400 font-medium truncate">${escapeHtml(item.date)} · ${escapeHtml(item.source)}</span>
          <div class="flex items-center gap-1 shrink-0">
            ${vidBadge}
            <span class="px-1.5 py-0.5 rounded border ${badgeCls}">${escapeHtml(item.status)}</span>
          </div>
        </div>
        <div class="text-sm font-medium text-slate-100 line-clamp-2 leading-snug">${escapeHtml(item.title)}</div>
        <div class="text-xs text-slate-400 line-clamp-2">${escapeHtml(snippet)}</div>
      </button>
    `;
  }).join("");

  listEl.querySelectorAll("button[data-item-id]").forEach(btn => {
    btn.addEventListener("click", () => {
      state.selectedId = btn.dataset.itemId;
      renderList();
      renderDetail();
    });
  });
}

function updateStatsUI() {
  const counts = { Draft: 0, Review: 0, "Siap Posting": 0, Published: 0 };
  state.items.forEach(it => {
    if (counts[it.status] !== undefined) counts[it.status] += 1;
  });
  document.getElementById("statTotal").textContent = state.items.length;
  document.getElementById("statDraft").textContent = counts["Draft"];
  document.getElementById("statReview").textContent = counts["Review"];
  document.getElementById("statReady").textContent = counts["Siap Posting"];
  document.getElementById("statPublished").textContent = counts["Published"];
}

function applyFilters() {
  const q = document.getElementById("searchInput").value.trim().toLowerCase();
  const dateVal = document.getElementById("dateFilter").value;
  const sourceVal = document.getElementById("sourceFilter").value;
  const statusVal = document.getElementById("statusFilter").value;

  state.filtered = state.items.filter(item => {
    if (dateVal && item.date !== dateVal) return false;
    if (sourceVal && item.source !== sourceVal) return false;
    if (statusVal && item.status !== statusVal) return false;
    if (q) {
      const hay = JSON.stringify(item).toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (!state.filtered.some(x => x.id === state.selectedId)) {
    state.selectedId = state.filtered.length ? state.filtered[0].id : null;
  }

  renderList();
  renderDetail();
}

function populateDropdown(selectId, values, defaultLabel) {
  const el = document.getElementById(selectId);
  const current = el.value;
  el.innerHTML = `<option value="">${defaultLabel}</option>` +
    values.map(v => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join("");
  if (values.includes(current)) el.value = current;
}

async function updateItemStatus(itemId, newStatus) {
  try {
    const res = await fetch("/api/status", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ item_id: itemId, status: newStatus }),
    });
    const out = await res.json();
    if (res.status === 402) {
      showToast(out.detail || "Batas harian paket Free tercapai.", true);
      if (typeof window.openUpgradeModal === "function") {
        window.openUpgradeModal(out.detail);
      }
      return false;
    }
    if (!res.ok) throw new Error(out.detail || "Gagal menyimpan status");
    const target = state.items.find(x => x.id === itemId);
    if (target) target.status = newStatus;
    updateStatsUI();
    applyFilters();
    if (typeof window.loadQuotaStatus === "function") {
      window.loadQuotaStatus();
    }
    showToast(`Status diperbarui ke "${newStatus}"`);
    return true;
  } catch (err) {
    showToast(err.message || "Gagal memperbarui status.", true);
    return false;
  }
}

async function loadDrafts() {
  try {
    const res = await fetch("/api/drafts");
    const data = await res.json();
    state.items = data.items || [];
    populateDropdown("dateFilter", data.dates || [], "Semua Tanggal");
    populateDropdown("sourceFilter", data.sources || [], "Semua Sumber");
    updateStatsUI();
    applyFilters();
  } catch (err) {
    showToast("Gagal memuat data dari server lokal.", true);
  }
}

document.getElementById("searchInput").addEventListener("input", applyFilters);
document.getElementById("dateFilter").addEventListener("change", applyFilters);
document.getElementById("sourceFilter").addEventListener("change", applyFilters);
document.getElementById("statusFilter").addEventListener("change", applyFilters);
document.getElementById("refreshBtn").addEventListener("click", async () => {
  await loadDrafts();
  if (typeof window.loadQuotaStatus === "function") {
    await window.loadQuotaStatus();
  }
  showToast("Data diperbarui.");
});

loadDrafts();