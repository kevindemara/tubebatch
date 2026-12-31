// TubeBatch — Frontend Controller

const QUALITY_LABELS = {
  '1080p': '1080p',
  '1080p_best': '1080p (Best Codec)',
  'best': 'Best Available',
  '720p': '720p',
  'audio': 'Audio Only',
};

const ACTIVE_STATUSES = new Set(['queued', 'fetching', 'downloading', 'merging']);

const state = {
  jobs: new Map(),
  jobOrder: [],
  settings: null,
  system: null,
  updateInfo: null,
  initialUpdateCheckDone: false,
  submitting: false,
  filter: 'all',
  eventSource: null,
};

const el = {
  engineStatus: document.getElementById('engineStatus'),
  engineStatusText: document.getElementById('engineStatusText'),
  proxyStatusBadge: document.getElementById('proxyStatusBadge'),
  updateStatusBtn: document.getElementById('updateStatusBtn'),
  updateStatusText: document.getElementById('updateStatusText'),
  openFolderBtn: document.getElementById('openFolderBtn'),
  settingsBtn: document.getElementById('settingsBtn'),
  quitBtn: document.getElementById('quitBtn'),
  downloadForm: document.getElementById('downloadForm'),
  urlInput: document.getElementById('urlInput'),
  pasteBtn: document.getElementById('pasteBtn'),
  clearInputBtn: document.getElementById('clearInputBtn'),
  linkCountBadge: document.getElementById('linkCountBadge'),
  qualitySelect: document.getElementById('qualitySelect'),
  currentFolderDisplay: document.getElementById('currentFolderDisplay'),
  quickChangeFolderBtn: document.getElementById('quickChangeFolderBtn'),
  startDownloadBtn: document.getElementById('startDownloadBtn'),
  startDownloadLabel: document.getElementById('startDownloadLabel'),
  statTotal: document.getElementById('statTotal'),
  statActive: document.getElementById('statActive'),
  statDone: document.getElementById('statDone'),
  statFailed: document.getElementById('statFailed'),
  retryFailedBtn: document.getElementById('retryFailedBtn'),
  cancelAllBtn: document.getElementById('cancelAllBtn'),
  clearFinishedBtn: document.getElementById('clearFinishedBtn'),
  overallProgressWrap: document.getElementById('overallProgressWrap'),
  overallProgressLabel: document.getElementById('overallProgressLabel'),
  overallProgressPct: document.getElementById('overallProgressPct'),
  overallProgressBar: document.getElementById('overallProgressBar'),
  queueList: document.getElementById('queueList'),
  emptyState: document.getElementById('emptyState'),
  filterTabs: Array.from(document.querySelectorAll('.filter-tab')),
  settingsDialog: document.getElementById('settingsDialog'),
  settingsForm: document.getElementById('settingsForm'),
  closeSettingsBtn: document.getElementById('closeSettingsBtn'),
  cancelSettingsBtn: document.getElementById('cancelSettingsBtn'),
  settingOutputDir: document.getElementById('settingOutputDir'),
  browseOutputDirBtn: document.getElementById('browseOutputDirBtn'),
  settingConcurrency: document.getElementById('settingConcurrency'),
  settingDelaySeconds: document.getElementById('settingDelaySeconds'),
  settingBatchThreshold: document.getElementById('settingBatchThreshold'),
  settingFilenameTemplate: document.getElementById('settingFilenameTemplate'),
  settingSkipExisting: document.getElementById('settingSkipExisting'),
  settingFailFastAuth: document.getElementById('settingFailFastAuth'),
  settingEmbedMetadata: document.getElementById('settingEmbedMetadata'),
  settingSubtitles: document.getElementById('settingSubtitles'),
  proxyDetails: document.getElementById('proxyDetails'),
  settingProxyEnabled: document.getElementById('settingProxyEnabled'),
  settingProxyUrl: document.getElementById('settingProxyUrl'),
  settingGeoProxyUrl: document.getElementById('settingGeoProxyUrl'),
  testProxyBtn: document.getElementById('testProxyBtn'),
  proxyTestResult: document.getElementById('proxyTestResult'),
  settingCookiesMode: document.getElementById('settingCookiesMode'),
  cookiesDetails: document.getElementById('cookiesDetails'),
  cookiesBrowserField: document.getElementById('cookiesBrowserField'),
  settingCookiesBrowser: document.getElementById('settingCookiesBrowser'),
  settingCookiesProfile: document.getElementById('settingCookiesProfile'),
  autoRefreshCookiesWrap: document.getElementById('autoRefreshCookiesWrap'),
  settingAutoRefreshCookies: document.getElementById('settingAutoRefreshCookies'),
  cookiesFileField: document.getElementById('cookiesFileField'),
  settingCookiesFile: document.getElementById('settingCookiesFile'),
  browseCookiesBtn: document.getElementById('browseCookiesBtn'),
  ytdlpVersionDetail: document.getElementById('ytdlpVersionDetail'),
  updatesSection: document.getElementById('updatesSection'),
  checkUpdatesBtn: document.getElementById('checkUpdatesBtn'),
  updateAllDepsBtn: document.getElementById('updateAllDepsBtn'),
  settingAutoCheckUpdates: document.getElementById('settingAutoCheckUpdates'),
  settingAutoUpdateOnStart: document.getElementById('settingAutoUpdateOnStart'),
  depsStatusBanner: document.getElementById('depsStatusBanner'),
  depsList: document.getElementById('depsList'),
  fsPickerDialog: document.getElementById('fsPickerDialog'),
  fsPickerTitle: document.getElementById('fsPickerTitle'),
  closeFsPickerBtn: document.getElementById('closeFsPickerBtn'),
  cancelFsPickerBtn: document.getElementById('cancelFsPickerBtn'),
  confirmFsPickerBtn: document.getElementById('confirmFsPickerBtn'),
  fsShortcutsBar: document.getElementById('fsShortcutsBar'),
  fsPathForm: document.getElementById('fsPathForm'),
  fsUpBtn: document.getElementById('fsUpBtn'),
  fsPathInput: document.getElementById('fsPathInput'),
  fsNewFolderToggleBtn: document.getElementById('fsNewFolderToggleBtn'),
  fsNewFolderForm: document.getElementById('fsNewFolderForm'),
  fsNewFolderInput: document.getElementById('fsNewFolderInput'),
  fsNewFolderCancelBtn: document.getElementById('fsNewFolderCancelBtn'),
  fsErrorMsg: document.getElementById('fsErrorMsg'),
  fsEntriesList: document.getElementById('fsEntriesList'),
  fsSelectedPreview: document.getElementById('fsSelectedPreview'),
  toastRegion: document.getElementById('toastRegion'),
  srAnnouncer: document.getElementById('srAnnouncer'),
};

const YT_URL_RE = /https?:\/\/(?:(?:www|m|music|studio)\.)?(?:youtube\.com|youtu\.be)\/[^\s<>"')]+/gi;

function detectUrlsClient(text) {
  const matches = text.match(YT_URL_RE) || [];
  const cleaned = matches.map((u) => u.replace(/[.,;!?]+$/, ''));
  return Array.from(new Set(cleaned));
}

function updateInputFeedback() {
  const urls = detectUrlsClient(el.urlInput.value);
  const count = urls.length;
  const quality = el.qualitySelect.value;
  const qLabel = QUALITY_LABELS[quality] || quality;

  el.linkCountBadge.textContent = count === 1 ? '1 link detected' : `${count} links detected`;
  el.linkCountBadge.classList.toggle('has-links', count > 0);
  el.startDownloadBtn.disabled = state.submitting || count === 0;
  if (state.submitting) return;

  if (count === 0) {
    el.startDownloadLabel.textContent = `Download in ${qLabel}`;
  } else if (count === 1) {
    el.startDownloadLabel.textContent = `Download 1 Link (${qLabel})`;
  } else {
    el.startDownloadLabel.textContent = `Download ${count} Links (${qLabel})`;
  }
}

// Accessible Toast Notifications
let toastCounter = 0;

function announceForScreenReaders(message) {
  if (typeof document.ariaNotify === 'function') {
    try {
      document.ariaNotify(message);
      return;
    } catch {
      // Fall back to live region
    }
  }
  el.srAnnouncer.textContent = '';
  requestAnimationFrame(() => {
    el.srAnnouncer.textContent = message;
  });
}

function repositionToasts() {
  const toasts = Array.from(el.toastRegion.querySelectorAll('.toast[popover]')).reverse();
  let offset = 0;
  for (const t of toasts) {
    t.style.setProperty('--toast-offset', `${offset}px`);
    offset += t.offsetHeight + 10;
  }
}

function showToast(message, level = 'info', autoDismissMs = 5500) {
  if (el.settingsDialog.open || el.fsPickerDialog.open) {
    announceForScreenReaders(message);
    return;
  }

  const toastId = `toast-${++toastCounter}`;
  const toast = document.createElement('div');
  toast.id = toastId;
  toast.className = `toast toast-${level}`;
  toast.setAttribute('popover', 'manual');

  const textSpan = document.createElement('span');
  textSpan.textContent = message;

  const closeBtn = document.createElement('button');
  closeBtn.type = 'button';
  closeBtn.className = 'toast-close';
  closeBtn.setAttribute('aria-label', 'Dismiss notification');
  closeBtn.setAttribute('popovertarget', toastId);
  closeBtn.setAttribute('popovertargetaction', 'hide');
  closeBtn.textContent = '×';

  toast.append(textSpan, closeBtn);
  el.toastRegion.appendChild(toast);

  const supportsPopover = Object.hasOwn(HTMLElement.prototype, 'popover') && typeof toast.showPopover === 'function';
  let timer = null;

  const cleanup = () => {
    if (timer) clearTimeout(timer);
    if (toast.isConnected) toast.remove();
    repositionToasts();
  };

  if (supportsPopover) {
    toast.addEventListener('toggle', (ev) => {
      if (ev.newState === 'closed') cleanup();
    });
    toast.showPopover();
  } else {
    toast.classList.add(':popover-open');
    closeBtn.addEventListener('click', cleanup);
  }
  repositionToasts();
  announceForScreenReaders(message);

  if (autoDismissMs > 0) {
    const scheduleDismiss = () => {
      timer = setTimeout(() => {
        if (toast.contains(document.activeElement)) {
          scheduleDismiss();
          return;
        }
        if (supportsPopover) {
          try { toast.hidePopover(); } catch { cleanup(); }
        } else {
          cleanup();
        }
      }, autoDismissMs);
    };
    scheduleDismiss();
  }
}

// Formatting Helpers
function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return '';
  const units = ['B', 'KB', 'MB', 'GB'];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return `${val >= 100 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`;
}

function formatSpeed(bps) {
  if (!bps || bps <= 0) return '';
  return `${formatBytes(bps)}/s`;
}

function formatDuration(sec) {
  if (!sec || sec <= 0) return '';
  const s = Math.floor(sec);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
  return `${m}:${String(r).padStart(2, '0')}`;
}

function formatEta(sec) {
  if (sec === null || sec === undefined || sec < 0) return '';
  if (sec < 60) return `${Math.ceil(sec)}s left`;
  const m = Math.floor(sec / 60);
  const s = Math.ceil(sec % 60);
  return `${m}m ${s}s left`;
}

function statusDisplay(status) {
  switch (status) {
    case 'queued': return 'Queued';
    case 'fetching': return 'Fetching info';
    case 'downloading': return 'Downloading';
    case 'merging': return 'Merging MP4';
    case 'completed': return 'Completed';
    case 'skipped': return 'Already exists';
    case 'failed': return 'Failed';
    case 'cancelled': return 'Cancelled';
    default: return status;
  }
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || data.error || `Request failed (${res.status})`);
  }
  return data;
}

// Rendering
function applySettingsToUI(settings) {
  if (!settings) return;
  state.settings = settings;
  el.currentFolderDisplay.textContent = settings.output_dir;
  el.currentFolderDisplay.title = settings.output_dir;
  if (settings.quality && QUALITY_LABELS[settings.quality]) {
    el.qualitySelect.value = settings.quality;
    updateInputFeedback();
  }
}

function applySystemToUI(system) {
  if (!system) return;
  state.system = system;
  const ready = Boolean(system.ffmpeg_ready && system.ytdlp_version);
  el.engineStatus.classList.toggle('is-ready', ready);
  el.engineStatus.classList.toggle('is-error', !ready);
  el.engineStatusText.textContent = ready
    ? `Ready · yt-dlp ${system.ytdlp_version}`
    : 'Engine warning (check settings)';
  el.ytdlpVersionDetail.textContent = `yt-dlp ${system.ytdlp_version || 'unknown'} · ffmpeg ${system.ffmpeg_ready ? 'ready' : 'missing'}${system.node_ready ? ' · Node.js ready' : ''}`;

  el.proxyStatusBadge.hidden = !system.proxy_active;
  el.proxyStatusBadge.title = system.proxy_display ? `Active proxy: ${system.proxy_display}` : '';
}

function matchesFilter(job) {
  if (state.filter === 'all') return true;
  if (state.filter === 'active') return ACTIVE_STATUSES.has(job.status);
  if (state.filter === 'completed') return job.status === 'completed' || job.status === 'skipped';
  if (state.filter === 'failed') return job.status === 'failed' || job.status === 'cancelled';
  return true;
}

function renderStatsAndToolbar() {
  const all = Array.from(state.jobs.values());
  let active = 0;
  let done = 0;
  let failed = 0;
  let finished = 0;
  let progressSum = 0;
  let activeBatchCount = 0;

  for (const job of all) {
    if (ACTIVE_STATUSES.has(job.status)) {
      active++;
      activeBatchCount++;
      progressSum += job.progress || 0;
    } else if (job.status === 'completed' || job.status === 'skipped') {
      done++;
      finished++;
    } else if (job.status === 'failed') {
      failed++;
    } else if (job.status === 'cancelled') {
      finished++;
    }
  }

  el.statTotal.textContent = String(all.length);
  el.statActive.textContent = String(active);
  el.statDone.textContent = String(done);
  el.statFailed.textContent = String(failed);

  el.retryFailedBtn.hidden = failed === 0;
  el.cancelAllBtn.hidden = active === 0;
  el.clearFinishedBtn.hidden = finished === 0;

  if (active > 0) {
    const pct = Math.round(progressSum / activeBatchCount);
    el.overallProgressWrap.hidden = false;
    el.overallProgressLabel.textContent = `Processing ${active} active ${active === 1 ? 'video' : 'videos'}… (${done} done)`;
    el.overallProgressPct.textContent = `${pct}%`;
    el.overallProgressBar.value = pct;
    el.overallProgressBar.textContent = `${pct}%`;
  } else {
    el.overallProgressWrap.hidden = true;
  }
}

function buildThumbPlaceholder() {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 160 90');
  svg.setAttribute('class', 'job-thumb');
  svg.innerHTML = '<rect width="160" height="90" fill="currentColor" opacity="0.08"/><path d="M70 33L96 45L70 57V33Z" fill="currentColor" opacity="0.35"/>';
  return svg;
}

function createJobElement(job) {
  const item = document.createElement('article');
  item.className = 'job-item';
  item.dataset.jobId = job.id;

  const thumbWrap = document.createElement('div');
  thumbWrap.className = 'job-thumb-wrap';

  const thumbSrc = job.thumbnail || (job.video_id ? `https://i.ytimg.com/vi/${encodeURIComponent(job.video_id)}/mqdefault.jpg` : '');
  if (thumbSrc) {
    const img = document.createElement('img');
    img.className = 'job-thumb';
    img.alt = '';
    img.loading = 'lazy';
    img.src = thumbSrc;
    img.addEventListener('error', () => img.replaceWith(buildThumbPlaceholder()), { once: true });
    thumbWrap.appendChild(img);
  } else {
    thumbWrap.appendChild(buildThumbPlaceholder());
  }

  const durSpan = document.createElement('span');
  durSpan.className = 'job-duration';
  durSpan.hidden = !job.duration;
  durSpan.textContent = formatDuration(job.duration);
  thumbWrap.appendChild(durSpan);

  const body = document.createElement('div');
  body.className = 'job-body';

  const top = document.createElement('div');
  top.className = 'job-top';
  const titleLink = document.createElement('a');
  titleLink.className = 'job-title';
  titleLink.target = '_blank';
  titleLink.rel = 'noopener noreferrer';
  titleLink.href = job.url;
  titleLink.textContent = job.title || job.url;
  top.appendChild(titleLink);

  const metaRow = document.createElement('div');
  metaRow.className = 'job-meta-row';

  const statusBadge = document.createElement('span');
  statusBadge.className = `badge badge-${job.status}`;
  statusBadge.textContent = statusDisplay(job.status);

  const resBadge = document.createElement('span');
  resBadge.className = 'badge badge-res';
  resBadge.textContent = job.resolution || QUALITY_LABELS[job.quality] || job.quality;

  const channelSpan = document.createElement('span');
  channelSpan.className = 'job-channel';
  channelSpan.textContent = job.channel || '';

  metaRow.append(statusBadge, resBadge, channelSpan);

  const progressRow = document.createElement('div');
  progressRow.className = 'job-progress-row';

  const progressBar = document.createElement('progress');
  progressBar.max = 100;
  progressBar.value = job.progress || 0;

  const progressStats = document.createElement('div');
  progressStats.className = 'job-progress-stats';
  const phaseSpan = document.createElement('span');
  phaseSpan.className = 'job-phase';
  const metricsSpan = document.createElement('span');
  metricsSpan.className = 'job-metrics';
  progressStats.append(phaseSpan, metricsSpan);
  progressRow.append(progressBar, progressStats);

  const errorBox = document.createElement('p');
  errorBox.className = 'job-error';
  errorBox.hidden = true;

  body.append(top, metaRow, progressRow, errorBox);

  const actions = document.createElement('div');
  actions.className = 'job-actions';

  item.append(thumbWrap, body, actions);
  updateJobElement(item, job);
  return item;
}

function updateJobElement(item, job) {
  const titleLink = item.querySelector('.job-title');
  if (titleLink.textContent !== (job.title || job.url)) {
    titleLink.textContent = job.title || job.url;
  }
  titleLink.title = job.title || job.url;

  const durSpan = item.querySelector('.job-duration');
  if (job.duration) {
    durSpan.textContent = formatDuration(job.duration);
    durSpan.hidden = false;
  }

  const statusBadge = item.querySelector('.job-meta-row .badge:first-child');
  statusBadge.className = `badge badge-${job.status}`;
  statusBadge.textContent = statusDisplay(job.status);

  const resBadge = item.querySelector('.badge-res');
  resBadge.textContent = job.resolution || QUALITY_LABELS[job.quality] || job.quality;

  const channelSpan = item.querySelector('.job-channel');
  channelSpan.textContent = job.channel ? `· ${job.channel}` : '';

  const progressRow = item.querySelector('.job-progress-row');
  const progressBar = item.querySelector('progress');
  const phaseSpan = item.querySelector('.job-phase');
  const metricsSpan = item.querySelector('.job-metrics');

  const showProgress = ACTIVE_STATUSES.has(job.status) || job.status === 'completed' || job.status === 'skipped';
  progressRow.hidden = !showProgress;

  if (job.status === 'fetching' || job.status === 'merging') {
    progressBar.removeAttribute('value');
  } else {
    progressBar.value = Math.min(100, Math.max(0, job.progress || 0));
  }

  phaseSpan.textContent = job.phase || statusDisplay(job.status);

  const parts = [];
  if (job.status === 'downloading') {
    parts.push(`${Math.round(job.progress || 0)}%`);
    if (job.total_bytes) {
      parts.push(`${formatBytes(job.downloaded_bytes)} / ${formatBytes(job.total_bytes)}`);
    } else if (job.downloaded_bytes) {
      parts.push(formatBytes(job.downloaded_bytes));
    }
    const spd = formatSpeed(job.speed);
    if (spd) parts.push(spd);
    const eta = formatEta(job.eta);
    if (eta) parts.push(eta);
  } else if (job.status === 'completed' || job.status === 'skipped') {
    if (job.filesize) parts.push(formatBytes(job.filesize));
    if (job.filename) parts.push(job.filename);
  }
  metricsSpan.textContent = parts.join(' · ');

  const errorBox = item.querySelector('.job-error');
  if (job.error) {
    errorBox.textContent = job.error;
    errorBox.hidden = false;
  } else {
    errorBox.hidden = true;
    errorBox.textContent = '';
  }

  const needsCookiesHint = Boolean(job.error && /cookies/i.test(job.error));
  const needsProxyHint = Boolean(job.error && /proxy/i.test(job.error));
  const actionKey = `${job.status}|${Boolean(job.filepath)}|${needsCookiesHint}|${needsProxyHint}`;
  if (item.dataset.actionKey !== actionKey) {
    item.dataset.actionKey = actionKey;
    const actions = item.querySelector('.job-actions');
    actions.replaceChildren();

    if ((job.status === 'completed' || job.status === 'skipped') && job.filepath) {
      const showBtn = document.createElement('button');
      showBtn.type = 'button';
      showBtn.className = 'btn btn-secondary btn-sm';
      showBtn.textContent = 'Show File';
      showBtn.addEventListener('click', () => revealFile(job.filepath));
      actions.appendChild(showBtn);
    }

    if (needsCookiesHint) {
      const cookiesBtn = document.createElement('button');
      cookiesBtn.type = 'button';
      cookiesBtn.className = 'btn btn-subtle btn-sm';
      cookiesBtn.textContent = 'Set Cookies';
      cookiesBtn.addEventListener('click', () => openSettingsDialog('cookies'));
      actions.appendChild(cookiesBtn);
    } else if (needsProxyHint) {
      const proxyBtn = document.createElement('button');
      proxyBtn.type = 'button';
      proxyBtn.className = 'btn btn-subtle btn-sm';
      proxyBtn.textContent = 'Proxy Settings';
      proxyBtn.addEventListener('click', () => openSettingsDialog('proxy'));
      actions.appendChild(proxyBtn);
    }

    if (job.status === 'failed' || job.status === 'cancelled') {
      const retryBtn = document.createElement('button');
      retryBtn.type = 'button';
      retryBtn.className = 'btn btn-secondary btn-sm';
      retryBtn.textContent = 'Retry';
      retryBtn.addEventListener('click', () => retryJob(job.id));
      actions.appendChild(retryBtn);
    }

    if (ACTIVE_STATUSES.has(job.status)) {
      const cancelBtn = document.createElement('button');
      cancelBtn.type = 'button';
      cancelBtn.className = 'btn btn-subtle btn-sm';
      cancelBtn.textContent = 'Cancel';
      cancelBtn.addEventListener('click', () => cancelJob(job.id));
      actions.appendChild(cancelBtn);
    } else {
      const removeBtn = document.createElement('button');
      removeBtn.type = 'button';
      removeBtn.className = 'icon-btn';
      removeBtn.title = 'Remove from list';
      removeBtn.setAttribute('aria-label', 'Remove from list');
      removeBtn.textContent = '×';
      removeBtn.addEventListener('click', () => removeJob(job.id));
      actions.appendChild(removeBtn);
    }
  }
}

function renderQueueFull() {
  const fragment = document.createDocumentFragment();
  let visibleCount = 0;

  for (const id of state.jobOrder) {
    const job = state.jobs.get(id);
    if (!job || !matchesFilter(job)) continue;
    visibleCount++;
    fragment.appendChild(createJobElement(job));
  }

  el.queueList.replaceChildren();
  if (visibleCount === 0) {
    el.queueList.appendChild(el.emptyState);
    el.emptyState.hidden = false;
  } else {
    el.queueList.appendChild(fragment);
  }
  renderStatsAndToolbar();
}

function upsertJob(job) {
  const existed = state.jobs.has(job.id);
  state.jobs.set(job.id, job);
  if (!existed) state.jobOrder.unshift(job.id);

  const existingNode = el.queueList.querySelector(`[data-job-id="${CSS.escape(job.id)}"]`);
  const shouldShow = matchesFilter(job);

  if (existingNode && shouldShow) {
    updateJobElement(existingNode, job);
    renderStatsAndToolbar();
  } else {
    renderQueueFull();
  }
}

// Actions
function confirmBatch(batch, changed) {
  const dialog = document.getElementById('batchDialog');
  const count = batch.resolved_count;
  const videos = count === 1 ? '1 video' : `${count} videos`;
  document.getElementById('batchTitle').textContent = changed ? 'Batch changed. Confirm again' : 'Confirm batch';
  document.getElementById('batchSummary').textContent =
    `Queue ${videos} (${QUALITY_LABELS[batch.quality]}) in this folder?`;
  document.getElementById('batchFolder').textContent = batch.output_dir;
  const limit = batch.batch_confirm_threshold;
  const reason = changed ? 'Review the updated batch before continuing.'
    : limit === 0 ? 'You chose to confirm every batch.'
    : `TubeBatch asks before queuing more than ${limit} ${limit === 1 ? 'video' : 'videos'}.`;
  const skipped = batch.duplicates_skipped;
  document.getElementById('batchDetails').textContent = skipped
    ? `${reason} Skipped ${skipped} duplicate${skipped === 1 ? '' : 's'}.` : reason;
  const errors = document.getElementById('batchErrors');
  errors.hidden = !batch.errors.length;
  errors.textContent = batch.errors.join(' ');
  document.getElementById('approveBatch').textContent = `Queue ${videos}`;
  dialog.returnValue = 'cancel';
  return new Promise(resolve => {
    dialog.addEventListener('close', () => resolve(dialog.returnValue === 'approve'), { once: true });
    dialog.showModal();
  });
}

async function submitLinks(event) {
  event.preventDefault();
  const text = el.urlInput.value.trim();
  if (!text || state.submitting) return;

  state.submitting = true;
  el.startDownloadBtn.disabled = true;
  el.startDownloadLabel.textContent = 'Checking links…';

  try {
    const request = { text, quality: el.qualitySelect.value };
    let res;
    while (true) {
      res = await api('/api/downloads', { method: 'POST', body: JSON.stringify(request) });
      if (!res.confirmation_required) break;
      if (!await confirmBatch(res, Boolean(request.confirmation_token))) return;
      request.confirmation_token = res.confirmation_token;
    }

    if (res.added && res.added.length > 0) {
      if (el.urlInput.value.trim() === text) el.urlInput.value = '';
      const msg = res.added.length === 1
        ? 'Added 1 video to the download queue.'
        : `Added ${res.added.length} videos to the download queue.`;
      const dupNote = res.duplicates_skipped > 0 ? ` (${res.duplicates_skipped} duplicate skipped)` : '';
      showToast(msg + dupNote, 'success');
    } else if (res.duplicates_skipped > 0) {
      showToast('All pasted links are already in the queue.', 'info');
    } else {
      showToast('No valid YouTube links found in the pasted text.', 'error');
    }

    if (res.errors && res.errors.length > 0) {
      showToast(res.errors[0], 'error', 8000);
    }
  } catch (err) {
    showToast(err.message, 'error');
  } finally {
    state.submitting = false;
    updateInputFeedback();
  }
}

async function cancelJob(id) {
  try {
    await api(`/api/downloads/${encodeURIComponent(id)}/cancel`, { method: 'POST' });
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function retryJob(id) {
  try {
    await api(`/api/downloads/${encodeURIComponent(id)}/retry`, { method: 'POST' });
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function removeJob(id) {
  try {
    await api(`/api/downloads/${encodeURIComponent(id)}`, { method: 'DELETE' });
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function revealFile(filepath) {
  try {
    await api('/api/open-folder', {
      method: 'POST',
      body: JSON.stringify({ reveal_file: filepath }),
    });
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function openDownloadFolder() {
  try {
    await api('/api/open-folder', { method: 'POST', body: JSON.stringify({}) });
  } catch (err) {
    showToast(err.message, 'error');
  }
}

// In-Browser Folder / File Picker
const fsPickerState = {
  mode: 'folder',
  currentPath: '',
  parentPath: null,
  selectedFile: '',
  onSelect: null,
};

async function loadFsDirectory(targetPath = '') {
  el.fsErrorMsg.hidden = true;
  el.fsErrorMsg.textContent = '';

  const params = new URLSearchParams({ mode: fsPickerState.mode });
  if (targetPath) params.set('path', targetPath);

  try {
    const data = await api(`/api/fs/list?${params.toString()}`);
    fsPickerState.currentPath = data.current_path;
    fsPickerState.parentPath = data.parent_path;
    fsPickerState.selectedFile = '';

    el.fsPathInput.value = data.current_path;
    el.fsUpBtn.disabled = !data.parent_path;
    updateFsConfirmState();

    el.fsShortcutsBar.replaceChildren();
    const currentLower = data.current_path.toLowerCase();
    for (const sc of data.shortcuts || []) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'fs-shortcut-btn';
      if (sc.path.toLowerCase() === currentLower) btn.classList.add('is-current');
      btn.textContent = sc.label;
      btn.title = sc.path;
      btn.addEventListener('click', () => loadFsDirectory(sc.path));
      el.fsShortcutsBar.appendChild(btn);
    }
    for (const drive of data.drives || []) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'fs-shortcut-btn';
      if (drive.toLowerCase() === currentLower) btn.classList.add('is-current');
      btn.textContent = drive;
      btn.addEventListener('click', () => loadFsDirectory(drive));
      el.fsShortcutsBar.appendChild(btn);
    }

    el.fsEntriesList.replaceChildren();
    const folders = data.folders || [];
    const files = fsPickerState.mode === 'file' ? (data.files || []) : [];

    if (folders.length === 0 && files.length === 0) {
      const empty = document.createElement('li');
      empty.className = 'fs-empty';
      empty.textContent = fsPickerState.mode === 'file'
        ? 'No subfolders or .txt files in this folder.'
        : 'No subfolders here. You can select this folder or create a new one.';
      el.fsEntriesList.appendChild(empty);
      return;
    }

    for (const folder of folders) {
      const li = document.createElement('li');
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'fs-entry-btn';
      btn.innerHTML = '<svg viewBox="0 0 20 20" width="16" height="16" fill="none" aria-hidden="true"><path d="M2.5 5.5A1.5 1.5 0 0 1 4 4h3.2a1.5 1.5 0 0 1 1.15.54l.8.96H16A1.5 1.5 0 0 1 17.5 7v7.5A1.5 1.5 0 0 1 16 16H4a1.5 1.5 0 0 1-1.5-1.5V5.5Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>';
      const nameSpan = document.createElement('span');
      nameSpan.className = 'fs-entry-name';
      nameSpan.textContent = folder.name;
      btn.appendChild(nameSpan);
      btn.addEventListener('click', () => loadFsDirectory(folder.path));
      li.appendChild(btn);
      el.fsEntriesList.appendChild(li);
    }

    for (const file of files) {
      const li = document.createElement('li');
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'fs-entry-btn';
      btn.innerHTML = '<svg viewBox="0 0 20 20" width="16" height="16" fill="none" aria-hidden="true"><path d="M5 3.5h6.5L15 7v9.5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-12a1 1 0 0 1 1-1Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>';
      const nameSpan = document.createElement('span');
      nameSpan.className = 'fs-entry-name';
      nameSpan.textContent = file.name;
      btn.appendChild(nameSpan);
      btn.addEventListener('click', () => {
        fsPickerState.selectedFile = file.path;
        for (const other of el.fsEntriesList.querySelectorAll('.fs-entry-btn.is-selected')) {
          other.classList.remove('is-selected');
        }
        btn.classList.add('is-selected');
        updateFsConfirmState();
      });
      btn.addEventListener('dblclick', () => {
        fsPickerState.selectedFile = file.path;
        confirmFsPickerSelection();
      });
      li.appendChild(btn);
      el.fsEntriesList.appendChild(li);
    }
  } catch (err) {
    el.fsErrorMsg.textContent = err.message;
    el.fsErrorMsg.hidden = false;
  }
}

function updateFsConfirmState() {
  if (fsPickerState.mode === 'folder') {
    el.fsSelectedPreview.textContent = fsPickerState.currentPath;
    el.fsSelectedPreview.title = fsPickerState.currentPath;
    el.confirmFsPickerBtn.disabled = !fsPickerState.currentPath;
    el.confirmFsPickerBtn.textContent = 'Select This Folder';
  } else {
    el.fsSelectedPreview.textContent = fsPickerState.selectedFile || 'Click a .txt file to select it';
    el.fsSelectedPreview.title = fsPickerState.selectedFile || '';
    el.confirmFsPickerBtn.disabled = !fsPickerState.selectedFile;
    el.confirmFsPickerBtn.textContent = 'Select File';
  }
}

function openFsPicker({ mode, initialPath, onSelect }) {
  fsPickerState.mode = mode;
  fsPickerState.selectedFile = '';
  fsPickerState.onSelect = onSelect;
  el.fsPickerTitle.textContent = mode === 'folder' ? 'Choose Download Folder' : 'Select cookies.txt File';
  el.fsNewFolderToggleBtn.hidden = mode !== 'folder';
  el.fsNewFolderForm.hidden = true;
  el.fsNewFolderInput.value = '';
  el.fsPickerDialog.showModal();
  loadFsDirectory(initialPath || '');
}

async function confirmFsPickerSelection() {
  const typedPath = el.fsPathInput.value.trim();
  const chosen = fsPickerState.mode === 'folder'
    ? (typedPath || fsPickerState.currentPath)
    : fsPickerState.selectedFile;
  if (!chosen) return;
  const cb = fsPickerState.onSelect;
  el.fsPickerDialog.close();
  if (cb) await cb(chosen);
}

function pickFolderAndSave(immediate = false) {
  const initialPath = immediate
    ? (state.settings ? state.settings.output_dir : '')
    : (el.settingOutputDir.value.trim() || (state.settings ? state.settings.output_dir : ''));

  openFsPicker({
    mode: 'folder',
    initialPath,
    onSelect: async (chosenPath) => {
      if (immediate) {
        try {
          const updated = await api('/api/settings', {
            method: 'PUT',
            body: JSON.stringify({ output_dir: chosenPath }),
          });
          applySettingsToUI(updated);
          showToast(`Download folder updated to ${updated.output_dir}`, 'success');
        } catch (err) {
          showToast(err.message, 'error');
        }
      } else {
        el.settingOutputDir.value = chosenPath;
      }
    },
  });
}

function pickCookiesFile() {
  const initialPath = el.settingCookiesFile.value.trim() || (state.settings ? state.settings.output_dir : '');
  openFsPicker({
    mode: 'file',
    initialPath,
    onSelect: (chosenPath) => {
      el.settingCookiesFile.value = chosenPath;
    },
  });
}

// Settings Dialog
function syncCookieFieldVisibility() {
  const mode = el.settingCookiesMode.value;
  el.cookiesBrowserField.hidden = mode !== 'browser';
  el.autoRefreshCookiesWrap.hidden = mode !== 'browser';
  el.cookiesFileField.hidden = mode !== 'file';
}

function renderUpdateInfo(info) {
  if (!info) return;
  state.updateInfo = info;

  const outdated = Number(info.outdated_count || 0);
  el.updateStatusBtn.hidden = outdated === 0;
  if (outdated > 0) {
    el.updateStatusText.textContent = outdated === 1 ? '↑ 1 Update' : `↑ ${outdated} Updates`;
    const names = (info.packages || [])
      .filter((p) => p.update_available)
      .map((p) => `${p.name} ${p.installed || '?'} → ${p.latest}`)
      .join(', ');
    el.updateStatusBtn.title = `Updates available: ${names}`;
  }

  el.depsList.replaceChildren();
  for (const pkg of info.packages || []) {
    const li = document.createElement('li');
    li.className = 'dep-row';

    const nameSpan = document.createElement('span');
    nameSpan.className = 'dep-name';
    nameSpan.textContent = pkg.name;

    const right = document.createElement('div');
    right.className = 'dep-versions';

    const verSpan = document.createElement('span');
    if (pkg.update_available && pkg.latest) {
      verSpan.textContent = `${pkg.installed || 'missing'} → ${pkg.latest}`;
    } else {
      verSpan.textContent = pkg.installed || 'not installed';
    }

    const badge = document.createElement('span');
    if (pkg.update_available) {
      badge.className = 'badge dep-badge-outdated';
      badge.textContent = 'Update';
    } else if (pkg.error) {
      badge.className = 'badge dep-badge-err';
      badge.textContent = 'Unchecked';
      badge.title = pkg.error;
    } else {
      badge.className = 'badge dep-badge-ok';
      badge.textContent = 'Up to date';
    }

    right.append(verSpan, badge);
    li.append(nameSpan, right);
    el.depsList.appendChild(li);
  }
}

async function checkDependencyUpdates(force = false, { showFeedback = false, allowAutoInstall = false } = {}) {
  el.checkUpdatesBtn.disabled = true;
  el.checkUpdatesBtn.textContent = 'Checking…';
  if (showFeedback) {
    el.depsStatusBanner.hidden = true;
  }
  try {
    const info = await api(`/api/updates/check?force=${force ? 'true' : 'false'}`);
    renderUpdateInfo(info);
    if (showFeedback) {
      el.depsStatusBanner.className = info.outdated_count > 0
        ? 'proxy-test-result is-warn'
        : (info.errors && info.errors.length > 0 ? 'proxy-test-result is-err' : 'proxy-test-result is-ok');
      el.depsStatusBanner.textContent = info.outdated_count > 0
        ? `${info.outdated_count} ${info.outdated_count === 1 ? 'dependency has' : 'dependencies have'} a newer version available.`
        : (info.errors && info.errors.length > 0
          ? 'Could not reach PyPI for one or more packages.'
          : 'All dependencies are up to date.');
      el.depsStatusBanner.hidden = false;
    }
    if (
      allowAutoInstall &&
      info.outdated_count > 0 &&
      state.settings &&
      state.settings.auto_update_on_start &&
      !Array.from(state.jobs.values()).some((j) => ACTIVE_STATUSES.has(j.status))
    ) {
      await installAllDependencyUpdates({ silentDialog: true });
    }
  } catch (err) {
    if (showFeedback) {
      el.depsStatusBanner.className = 'proxy-test-result is-err';
      el.depsStatusBanner.textContent = err.message;
      el.depsStatusBanner.hidden = false;
    }
  } finally {
    el.checkUpdatesBtn.disabled = false;
    el.checkUpdatesBtn.textContent = 'Check Now';
  }
}

async function installAllDependencyUpdates({ silentDialog = false } = {}) {
  el.updateAllDepsBtn.disabled = true;
  el.checkUpdatesBtn.disabled = true;
  el.updateAllDepsBtn.textContent = 'Updating…';
  el.depsStatusBanner.hidden = true;

  try {
    const res = await api('/api/updates/install', { method: 'POST' });
    if (res.system) applySystemToUI(res.system);
    if (res.check) renderUpdateInfo(res.check);

    const msg = res.restart_recommended
      ? `${res.message} Restart TubeBatch to apply server package updates.`
      : res.message;

    if (!silentDialog && el.settingsDialog.open) {
      el.depsStatusBanner.className = 'proxy-test-result is-ok';
      el.depsStatusBanner.textContent = msg;
      el.depsStatusBanner.hidden = false;
      announceForScreenReaders(msg);
    } else {
      showToast(msg, 'success', 7500);
    }
  } catch (err) {
    if (!silentDialog && el.settingsDialog.open) {
      el.depsStatusBanner.className = 'proxy-test-result is-err';
      el.depsStatusBanner.textContent = `Update failed: ${err.message}`;
      el.depsStatusBanner.hidden = false;
      announceForScreenReaders(err.message);
    } else {
      showToast(`Auto-update failed: ${err.message}`, 'error', 8000);
    }
  } finally {
    el.updateAllDepsBtn.disabled = false;
    el.checkUpdatesBtn.disabled = false;
    el.updateAllDepsBtn.textContent = 'Update All';
  }
}

function openSettingsDialog(focusSection = null) {
  el.proxyTestResult.hidden = true;
  el.proxyTestResult.textContent = '';
  el.depsStatusBanner.hidden = true;
  el.depsStatusBanner.textContent = '';

  if (state.settings) {
    el.settingOutputDir.value = state.settings.output_dir || '';
    el.settingConcurrency.value = String(state.settings.concurrency || 2);
    el.settingDelaySeconds.value = String(state.settings.delay_seconds ?? 3);
    el.settingBatchThreshold.value = String(state.settings.batch_confirm_threshold);
    el.settingFilenameTemplate.value = state.settings.filename_template || 'title';
    el.settingSkipExisting.checked = Boolean(state.settings.skip_existing);
    el.settingFailFastAuth.checked = state.settings.fail_fast_auth !== false;
    el.settingEmbedMetadata.checked = Boolean(state.settings.embed_metadata);
    el.settingSubtitles.checked = Boolean(state.settings.write_subtitles);
    el.settingProxyEnabled.checked = Boolean(state.settings.proxy_enabled);
    el.settingProxyUrl.value = state.settings.proxy_url || '';
    el.settingGeoProxyUrl.value = state.settings.geo_verification_proxy || '';
    el.settingCookiesMode.value = state.settings.cookies_mode || 'none';
    el.settingCookiesBrowser.value = state.settings.cookies_browser || 'firefox';
    el.settingCookiesProfile.value = state.settings.cookies_profile || '';
    el.settingAutoRefreshCookies.checked = state.settings.auto_refresh_cookies !== false;
    el.settingCookiesFile.value = state.settings.cookies_file || '';
    el.settingAutoCheckUpdates.checked = state.settings.auto_check_updates !== false;
    el.settingAutoUpdateOnStart.checked = Boolean(state.settings.auto_update_on_start);
    syncCookieFieldVisibility();
  }
  el.proxyDetails.open = Boolean(focusSection === 'proxy' || (state.settings && state.settings.proxy_enabled));
  el.cookiesDetails.open = Boolean(focusSection === 'cookies' || (state.settings && state.settings.cookies_mode !== 'none'));

  if (!state.updateInfo) {
    checkDependencyUpdates(false);
  } else {
    renderUpdateInfo(state.updateInfo);
  }

  el.settingsDialog.showModal();
  if (focusSection === 'cookies') {
    el.settingCookiesMode.focus();
  } else if (focusSection === 'proxy') {
    el.settingProxyUrl.focus();
  } else if (focusSection === 'updates') {
    el.updatesSection.scrollIntoView({ block: 'nearest' });
    el.updateAllDepsBtn.focus();
  }
}

async function testProxyFromDialog() {
  const proxyUrl = el.settingProxyUrl.value.trim();
  if (!proxyUrl) {
    el.proxyTestResult.className = 'proxy-test-result is-err';
    el.proxyTestResult.textContent = 'Enter a Proxy URL first.';
    el.proxyTestResult.hidden = false;
    return;
  }

  el.testProxyBtn.disabled = true;
  el.testProxyBtn.textContent = 'Testing…';
  el.proxyTestResult.hidden = true;

  try {
    const res = await api('/api/test-proxy', {
      method: 'POST',
      body: JSON.stringify({ proxy_url: proxyUrl }),
    });
    if (res.ok) {
      el.proxyTestResult.className = 'proxy-test-result is-ok';
      el.proxyTestResult.textContent = `Proxy reachable (${res.latency_ms} ms) via ${res.proxy}`;
    } else {
      el.proxyTestResult.className = 'proxy-test-result is-err';
      el.proxyTestResult.textContent = `Proxy test failed: ${res.error}`;
    }
    el.proxyTestResult.hidden = false;
  } catch (err) {
    el.proxyTestResult.className = 'proxy-test-result is-err';
    el.proxyTestResult.textContent = err.message;
    el.proxyTestResult.hidden = false;
  } finally {
    el.testProxyBtn.disabled = false;
    el.testProxyBtn.textContent = 'Test Proxy';
  }
}

async function saveSettings(event) {
  event.preventDefault();
  const payload = {
    output_dir: el.settingOutputDir.value.trim(),
    concurrency: Number(el.settingConcurrency.value),
    delay_seconds: Number(el.settingDelaySeconds.value),
    batch_confirm_threshold: el.settingBatchThreshold.valueAsNumber,
    filename_template: el.settingFilenameTemplate.value,
    skip_existing: el.settingSkipExisting.checked,
    fail_fast_auth: el.settingFailFastAuth.checked,
    embed_metadata: el.settingEmbedMetadata.checked,
    write_subtitles: el.settingSubtitles.checked,
    proxy_enabled: el.settingProxyEnabled.checked,
    proxy_url: el.settingProxyUrl.value.trim(),
    geo_verification_proxy: el.settingGeoProxyUrl.value.trim(),
    cookies_mode: el.settingCookiesMode.value,
    cookies_browser: el.settingCookiesBrowser.value,
    cookies_profile: el.settingCookiesProfile.value.trim(),
    auto_refresh_cookies: el.settingAutoRefreshCookies.checked,
    cookies_file: el.settingCookiesFile.value.trim(),
    auto_check_updates: el.settingAutoCheckUpdates.checked,
    auto_update_on_start: el.settingAutoUpdateOnStart.checked,
  };

  try {
    const updated = await api('/api/settings', {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
    applySettingsToUI(updated);
    el.settingsDialog.close();
    showToast('Settings saved.', 'success');
  } catch (err) {
    el.proxyTestResult.className = 'proxy-test-result is-err';
    el.proxyTestResult.textContent = err.message;
    el.proxyTestResult.hidden = false;
    announceForScreenReaders(err.message);
  }
}

// Fallback light-dismiss for browsers without <dialog closedby="any">
if (!('closedBy' in HTMLDialogElement.prototype)) {
  for (const dlg of [el.settingsDialog, el.fsPickerDialog]) {
    dlg.addEventListener('click', (event) => {
      if (event.target !== dlg) return;
      const rect = dlg.getBoundingClientRect();
      const inside = (
        rect.top <= event.clientY &&
        event.clientY <= rect.top + rect.height &&
        rect.left <= event.clientX &&
        event.clientX <= rect.left + rect.width
      );
      if (!inside) dlg.close();
    });
  }
}

// Live Server-Sent Events
function connectEvents() {
  if (state.eventSource) state.eventSource.close();
  const es = new EventSource('/api/events');
  state.eventSource = es;

  es.addEventListener('init', (ev) => {
    const data = JSON.parse(ev.data);
    applySettingsToUI(data.settings);
    applySystemToUI(data.system);
    state.jobs.clear();
    state.jobOrder = [];
    for (const job of data.jobs || []) {
      state.jobs.set(job.id, job);
      state.jobOrder.push(job.id);
    }
    renderQueueFull();

    if (!state.initialUpdateCheckDone) {
      state.initialUpdateCheckDone = true;
      if (!data.settings || data.settings.auto_check_updates !== false) {
        checkDependencyUpdates(false, { allowAutoInstall: true });
      }
    }
  });

  es.addEventListener('job_update', (ev) => upsertJob(JSON.parse(ev.data)));

  es.addEventListener('jobs_added', (ev) => {
    const jobs = JSON.parse(ev.data);
    for (const job of jobs) {
      if (!state.jobs.has(job.id)) state.jobOrder.unshift(job.id);
      state.jobs.set(job.id, job);
    }
    renderQueueFull();
  });

  es.addEventListener('jobs_removed', (ev) => {
    const ids = new Set(JSON.parse(ev.data));
    for (const id of ids) state.jobs.delete(id);
    state.jobOrder = state.jobOrder.filter((id) => !ids.has(id));
    renderQueueFull();
  });

  es.addEventListener('settings_updated', (ev) => {
    const payload = JSON.parse(ev.data);
    if (payload.settings) {
      applySettingsToUI(payload.settings);
      if (payload.system) applySystemToUI(payload.system);
    } else {
      applySettingsToUI(payload);
    }
  });

  es.addEventListener('notice', (ev) => {
    const notice = JSON.parse(ev.data);
    showToast(notice.message, notice.level || 'info');
  });

  es.onerror = () => {
    el.engineStatus.classList.remove('is-ready');
    el.engineStatus.classList.add('is-error');
    el.engineStatusText.textContent = 'Reconnecting…';
  };
}

// Event Wiring
el.urlInput.addEventListener('input', updateInputFeedback);
el.urlInput.addEventListener('keydown', (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter' && !el.startDownloadBtn.disabled) {
    el.downloadForm.requestSubmit();
  }
});

el.qualitySelect.addEventListener('change', async () => {
  updateInputFeedback();
  try {
    await api('/api/settings', {
      method: 'PUT',
      body: JSON.stringify({ quality: el.qualitySelect.value }),
    });
  } catch {
    // Non-fatal
  }
});

el.downloadForm.addEventListener('submit', submitLinks);

el.pasteBtn.addEventListener('click', async () => {
  try {
    const clip = await navigator.clipboard.readText();
    if (!clip) {
      showToast('Clipboard is empty.', 'info');
      return;
    }
    const existing = el.urlInput.value.trim();
    el.urlInput.value = existing ? `${existing}\n${clip}` : clip;
    updateInputFeedback();
    el.urlInput.focus();
  } catch {
    showToast('Clipboard access blocked by browser — press Ctrl+V directly in the box.', 'info');
    el.urlInput.focus();
  }
});

el.clearInputBtn.addEventListener('click', () => {
  el.urlInput.value = '';
  updateInputFeedback();
  el.urlInput.focus();
});

el.openFolderBtn.addEventListener('click', openDownloadFolder);
el.quickChangeFolderBtn.addEventListener('click', () => pickFolderAndSave(true));
el.settingsBtn.addEventListener('click', () => openSettingsDialog(null));
el.proxyStatusBadge.addEventListener('click', () => openSettingsDialog('proxy'));
el.updateStatusBtn.addEventListener('click', () => openSettingsDialog('updates'));
el.checkUpdatesBtn.addEventListener('click', () => checkDependencyUpdates(true, { showFeedback: true }));
el.updateAllDepsBtn.addEventListener('click', () => installAllDependencyUpdates({ silentDialog: false }));
el.closeSettingsBtn.addEventListener('click', () => el.settingsDialog.close());
el.cancelSettingsBtn.addEventListener('click', () => el.settingsDialog.close());
el.settingsForm.addEventListener('submit', saveSettings);
el.browseOutputDirBtn.addEventListener('click', () => pickFolderAndSave(false));
el.browseCookiesBtn.addEventListener('click', pickCookiesFile);
el.settingCookiesMode.addEventListener('change', syncCookieFieldVisibility);
el.testProxyBtn.addEventListener('click', testProxyFromDialog);

// Folder / File Picker Wiring
el.closeFsPickerBtn.addEventListener('click', () => el.fsPickerDialog.close());
el.cancelFsPickerBtn.addEventListener('click', () => el.fsPickerDialog.close());
el.confirmFsPickerBtn.addEventListener('click', confirmFsPickerSelection);
el.fsUpBtn.addEventListener('click', () => {
  if (fsPickerState.parentPath) loadFsDirectory(fsPickerState.parentPath);
});
el.fsPathForm.addEventListener('submit', (ev) => {
  ev.preventDefault();
  const target = el.fsPathInput.value.trim();
  if (target) loadFsDirectory(target);
});
el.fsNewFolderToggleBtn.addEventListener('click', () => {
  el.fsNewFolderForm.hidden = !el.fsNewFolderForm.hidden;
  if (!el.fsNewFolderForm.hidden) {
    el.fsNewFolderInput.value = '';
    el.fsNewFolderInput.focus();
  }
});
el.fsNewFolderCancelBtn.addEventListener('click', () => {
  el.fsNewFolderForm.hidden = true;
});
el.fsNewFolderForm.addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const name = el.fsNewFolderInput.value.trim();
  if (!name) return;
  el.fsErrorMsg.hidden = true;
  try {
    const res = await api('/api/fs/mkdir', {
      method: 'POST',
      body: JSON.stringify({ parent: fsPickerState.currentPath, name }),
    });
    el.fsNewFolderForm.hidden = true;
    await loadFsDirectory(res.path);
  } catch (err) {
    el.fsErrorMsg.textContent = err.message;
    el.fsErrorMsg.hidden = false;
  }
});

el.retryFailedBtn.addEventListener('click', async () => {
  try {
    await api('/api/downloads/retry-failed', { method: 'POST' });
  } catch (err) {
    showToast(err.message, 'error');
  }
});

el.cancelAllBtn.addEventListener('click', async () => {
  try {
    await api('/api/downloads/cancel-all', { method: 'POST' });
    showToast('Cancelled active downloads.', 'info');
  } catch (err) {
    showToast(err.message, 'error');
  }
});

el.clearFinishedBtn.addEventListener('click', async () => {
  try {
    await api('/api/downloads/clear-finished', { method: 'POST' });
  } catch (err) {
    showToast(err.message, 'error');
  }
});

for (const tab of el.filterTabs) {
  tab.addEventListener('click', () => {
    state.filter = tab.dataset.filter;
    for (const t of el.filterTabs) {
      const active = t === tab;
      t.classList.toggle('is-active', active);
      t.setAttribute('aria-selected', String(active));
    }
    renderQueueFull();
  });
}

el.quitBtn.addEventListener('click', async () => {
  try {
    await api('/api/shutdown', { method: 'POST' });
    if (state.eventSource) state.eventSource.close();
    el.engineStatus.classList.remove('is-ready');
    el.engineStatusText.textContent = 'Stopped';
    showToast('Local downloader server stopped. You can close this browser tab.', 'info', 0);
  } catch {
    showToast('Server stopped. You can close this tab.', 'info', 0);
  }
});

updateInputFeedback();
connectEvents();
