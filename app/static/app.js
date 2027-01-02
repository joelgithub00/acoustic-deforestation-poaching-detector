/* Acoustic Sentinel — dashboard controller (no framework, no external assets) */

(() => {
  'use strict';

  const SEVERITY_RANK = { critical: 4, high: 3, medium: 2, low: 1, none: 0 };
  const SEVERITY_LABEL = { critical: 'Critical', high: 'High', medium: 'Medium', low: 'Low', none: 'None' };
  const RISK_SHORT = { critical: 'Critical', high: 'High', medium: 'Elevated', low: 'Low', none: 'None' };
  const CATEGORY_META = {
    gunshot: { color: '#ff6b5e', label: 'Gunshot / explosive' },
    chainsaw: { color: '#ff9f5a', label: 'Chainsaw / sawing' },
    vehicle: { color: '#f0c15b', label: 'Vehicle / engine' },
    human: { color: '#7bb9df', label: 'Human activity' },
  };
  const CATEGORY_ORDER = ['gunshot', 'chainsaw', 'vehicle', 'human'];
  const FALLBACK_EXTENSIONS = ['.wav', '.flac', '.ogg', '.mp3', '.aiff', '.aif'];

  // Static, trusted SVG markup only. Never pass user data into icon().
  const ICONS = {
    check:
      '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><path d="m4.5 10.5 3.5 3.5 7.5-8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    wave:
      '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><path d="M2 10h3l2-5 3 10 2.5-7 1.5 2h4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    info:
      '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><circle cx="10" cy="10" r="7" stroke="currentColor" stroke-width="1.6"/><path d="M10 9v4.5" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/><circle cx="10" cy="6.3" r="1" fill="currentColor"/></svg>',
    alert:
      '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><path d="M10 3.2 2.8 16h14.4L10 3.2Z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/><path d="M10 8v3.4" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/><circle cx="10" cy="13.8" r=".9" fill="currentColor"/></svg>',
  };

  const state = {
    health: null,
    selectedFile: null,
    selectedSource: null,
    lastDemoSite: null,
    busy: false,
    demoLoading: false,
    alertFilter: 'unacknowledged',
    currentAnalysis: null,
    toastTimer: null,
    fieldDevices: [],
    fieldSelectedDeviceId: null,
    fieldEvents: [],
    fieldEventsDeviceId: null,
    fieldEventCounts: null,
    fieldPollTimer: null,
  };

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  // ------------------------------------------------------------------ helpers
  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === 'class') {
        node.className = value;
      } else if (key === 'text') {
        node.textContent = String(value);
      } else if (key === 'dataset') {
        Object.assign(node.dataset, value);
      } else if (key === 'style' && typeof value === 'object') {
        for (const [prop, propValue] of Object.entries(value)) {
          if (prop.startsWith('--')) node.style.setProperty(prop, String(propValue));
          else node.style[prop] = propValue;
        }
      } else if (key.startsWith('on') && typeof value === 'function') {
        node.addEventListener(key.slice(2).toLowerCase(), value);
      } else if (value === true) {
        node.setAttribute(key, '');
      } else {
        node.setAttribute(key, String(value));
      }
    }
    const appendChildren = (child) => {
      if (child === null || child === undefined || child === false) return;
      if (Array.isArray(child)) {
        child.forEach(appendChildren);
      } else if (child instanceof Node) {
        node.append(child);
      } else {
        node.append(document.createTextNode(String(child)));
      }
    };
    appendChildren(children);
    return node;
  }

  function icon(name, className = '') {
    const span = document.createElement('span');
    span.className = className;
    span.setAttribute('aria-hidden', 'true');
    span.innerHTML = ICONS[name] || '';
    return span;
  }

  async function api(path, options = {}) {
    const response = await fetch(path, options);
    let data = null;
    try {
      data = await response.json();
    } catch {
      data = null;
    }
    if (!response.ok) {
      let message = '';
      const detail = data && data.detail;
      if (Array.isArray(detail)) {
        message = detail.map((item) => (item && (item.msg || item.message)) || JSON.stringify(item)).join('; ');
      } else if (typeof detail === 'string') {
        message = detail;
      }
      throw new Error(message || `Request failed (HTTP ${response.status}).`);
    }
    return data;
  }

  function prefersReducedMotion() {
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  function formatBytes(bytes) {
    const value = Number(bytes) || 0;
    if (value < 1024) return `${Math.round(value)} B`;
    if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
    return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  }

  function formatDuration(seconds) {
    const value = Math.max(0, Number(seconds) || 0);
    if (value >= 60) {
      const minutes = Math.floor(value / 60);
      const remainder = Math.round(value - minutes * 60);
      return `${minutes}m ${String(remainder).padStart(2, '0')}s`;
    }
    return `${value.toFixed(1)} s`;
  }

  function formatLongDuration(seconds) {
    const value = Math.max(0, Number(seconds) || 0);
    if (value >= 60 && Math.abs(value % 60) < 0.01) {
      const minutes = Math.round(value / 60);
      return `${minutes} minute${minutes === 1 ? '' : 's'}`;
    }
    return `${Math.round(value)} seconds`;
  }

  function formatTimestamp(seconds) {
    const value = Math.max(0, Number(seconds) || 0);
    if (value >= 60) {
      const minutes = Math.floor(value / 60);
      const remainder = value - minutes * 60;
      return `${minutes}:${remainder.toFixed(1).padStart(4, '0')}`;
    }
    return `${value.toFixed(1)}s`;
  }

  function formatAxisTime(seconds, duration) {
    if (duration >= 60) {
      const minutes = Math.floor(seconds / 60);
      const remainder = Math.round(seconds - minutes * 60);
      return `${minutes}:${String(remainder).padStart(2, '0')}`;
    }
    if (Math.abs(seconds) < 0.05) return '0s';
    return `${seconds.toFixed(1)}s`;
  }

  function formatDateTime(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return 'Unknown time';
    try {
      return new Intl.DateTimeFormat(undefined, {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      }).format(date);
    } catch {
      return date.toLocaleString();
    }
  }

  function formatRelative(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return 'Unknown time';
    const diff = (Date.now() - date.getTime()) / 1000;
    if (diff < 60) return 'Just now';
    if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
    return formatDateTime(iso);
  }

  function formatUptime(milliseconds) {
    let total = Math.max(0, Math.floor((Number(milliseconds) || 0) / 1000));
    const days = Math.floor(total / 86400);
    total %= 86400;
    const hours = Math.floor(total / 3600);
    total %= 3600;
    const minutes = Math.floor(total / 60);
    const seconds = total % 60;
    if (days > 0) return `${days}d ${hours}h`;
    if (hours > 0) return `${hours}h ${String(minutes).padStart(2, '0')}m`;
    if (minutes > 0) return `${minutes}m ${String(seconds).padStart(2, '0')}s`;
    return `${seconds}s`;
  }

  function hexToRgba(hex, alpha) {
    const raw = String(hex).replace('#', '');
    const normalized = raw.length === 3 ? raw.split('').map((char) => char + char).join('') : raw;
    const value = Number.parseInt(normalized, 16);
    if (!Number.isFinite(value)) return `rgba(183, 224, 122, ${alpha})`;
    const red = (value >> 16) & 255;
    const green = (value >> 8) & 255;
    const blue = value & 255;
    return `rgba(${red}, ${green}, ${blue}, ${alpha})`;
  }

  function showToast(message) {
    const toast = $('#toast');
    if (!toast) return;
    toast.textContent = message;
    toast.hidden = false;
    toast.style.animation = 'none';
    void toast.offsetWidth;
    toast.style.animation = '';
    window.clearTimeout(state.toastTimer);
    state.toastTimer = window.setTimeout(() => {
      toast.hidden = true;
    }, 3800);
  }

  function showError(message, { scroll = true } = {}) {
    const box = $('#analysisError');
    if (!box) return;
    if (!message) {
      box.hidden = true;
      box.textContent = '';
      return;
    }
    box.textContent = message;
    box.hidden = false;
    if (scroll) {
      box.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'nearest' });
    }
  }

  function emptyState({ iconName = 'info', title, text, compact = false, info = false }) {
    return el('div', { class: `empty-state${compact ? ' compact' : ''}` }, [
      el('span', { class: `empty-icon${info ? ' empty-icon-info' : ''}`, 'aria-hidden': 'true' }, [icon(iconName)]),
      el('strong', { text: title }),
      text ? el('span', { text }) : null,
    ]);
  }

  // ---------------------------------------------------------------- hero bars
  function buildHeroBars() {
    const container = $('#heroBars');
    if (!container) return;
    const count = 36;
    for (let index = 0; index < count; index += 1) {
      const envelope = Math.sin(((index + 2) / (count + 3)) * Math.PI);
      const noise = Math.sin((index + 1) * 12.9898) * 43758.5453;
      const random = noise - Math.floor(noise);
      const height = Math.max(10, Math.round(10 + envelope * 63 + random * 18));
      let className = 'hero-bar';
      if (index === 25) className += ' is-critical';
      else if (index === 13 || index === 24 || index === 26) className += ' is-accent';
      const bar = el('span', { class: className, 'aria-hidden': 'true' });
      bar.style.setProperty('--h', String(height));
      bar.style.setProperty('--dur', `${(2.6 + random * 2.8).toFixed(2)}s`);
      bar.style.setProperty('--delay', `${(-random * 4).toFixed(2)}s`);
      container.append(bar);
    }
  }

  // ----------------------------------------------------------------- controls
  function syncControls() {
    const modelOffline = !(state.health && state.health.model_available);
    const locked = state.busy || state.demoLoading || modelOffline;
    const analyzeBtn = $('#analyzeBtn');
    const dropzone = $('#dropzone');
    const fileInput = $('#fileInput');
    const removeBtn = $('#removeFileBtn');
    if (analyzeBtn) analyzeBtn.disabled = locked || !state.selectedFile;
    if (dropzone) dropzone.classList.toggle('is-disabled', locked);
    if (fileInput) fileInput.disabled = locked;
    if (removeBtn) removeBtn.disabled = state.busy || state.demoLoading || !state.selectedFile;
    $$('.demo-chip').forEach((button) => {
      button.disabled = locked;
    });
  }

  function setBusy(busy) {
    state.busy = Boolean(busy);
    const progress = $('#analysisProgress');
    const spinner = $('#analyzeSpinner');
    const label = $('#analyzeBtnLabel');
    const button = $('#analyzeBtn');
    if (progress) progress.hidden = !state.busy;
    if (spinner) spinner.hidden = !state.busy;
    if (label) label.textContent = state.busy ? 'Analyzing…' : 'Analyze recording';
    if (button) button.setAttribute('aria-busy', state.busy ? 'true' : 'false');
    syncControls();
  }

  function updateSelectedFileUI(file, meta = null) {
    const name = $('#selectedName');
    const metaEl = $('#selectedMeta');
    const wrap = $('#selectedFile');
    if (name) name.textContent = file.name;
    if (metaEl) metaEl.textContent = meta || `${formatBytes(file.size)} · Ready to analyze`;
    if (wrap) wrap.hidden = false;
  }

  function clearSelectedFile() {
    if (state.busy || state.demoLoading) return;
    state.selectedFile = null;
    state.selectedSource = null;
    const wrap = $('#selectedFile');
    if (wrap) wrap.hidden = true;
    $('#siteInput').value = '';
    showError(null);
    syncControls();
  }

  function chooseFile(file) {
    if (state.busy || state.demoLoading || !file) return;
    const match = /\.([^.]+)$/.exec(file.name || '');
    const extension = match ? `.${match[1].toLowerCase()}` : '';
    const allowed = (state.health && state.health.limits && state.health.limits.supported_extensions) || FALLBACK_EXTENSIONS;
    if (!extension || !allowed.includes(extension)) {
      showError(`Unsupported file type${extension ? ` (${extension})` : ''}. Use one of: ${allowed.join(', ')}.`);
      return;
    }
    const maxMb = (state.health && state.health.limits && state.health.limits.max_upload_mb) || 50;
    if (file.size === 0) {
      showError('That file is empty. Choose a recording that contains audio.');
      return;
    }
    if (file.size > maxMb * 1024 * 1024) {
      showError(`That file is ${formatBytes(file.size)}. The limit is ${maxMb} MB.`);
      return;
    }

    showError(null);
    if (state.selectedSource === 'demo' && state.lastDemoSite !== null) {
      const siteInput = $('#siteInput');
      if (siteInput && siteInput.value === state.lastDemoSite) siteInput.value = '';
    }
    state.selectedFile = file;
    state.selectedSource = 'upload';
    updateSelectedFileUI(file);
    syncControls();
  }

  function bindUpload() {
    const dropzone = $('#dropzone');
    const input = $('#fileInput');
    if (!dropzone || !input) return;

    const openPicker = () => {
      if (input.disabled) return;
      input.click();
    };

    dropzone.addEventListener('click', (event) => {
      if (event.target === input) return;
      openPicker();
    });
    dropzone.addEventListener('keydown', (event) => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        openPicker();
      }
    });
    input.addEventListener('change', () => {
      const file = input.files && input.files[0];
      input.value = '';
      if (file) chooseFile(file);
    });

    ['dragenter', 'dragover'].forEach((type) => {
      dropzone.addEventListener(type, (event) => {
        event.preventDefault();
        if (!dropzone.classList.contains('is-disabled')) dropzone.classList.add('is-dragover');
      });
    });
    dropzone.addEventListener('dragleave', (event) => {
      event.preventDefault();
      if (!dropzone.contains(event.relatedTarget)) dropzone.classList.remove('is-dragover');
    });
    dropzone.addEventListener('drop', (event) => {
      event.preventDefault();
      dropzone.classList.remove('is-dragover');
      if (dropzone.classList.contains('is-disabled')) return;
      const file = event.dataTransfer && event.dataTransfer.files && event.dataTransfer.files[0];
      if (file) chooseFile(file);
    });

    // Stop a missed drop from navigating the browser to the audio file.
    window.addEventListener('dragover', (event) => {
      if (event.dataTransfer && Array.from(event.dataTransfer.types || []).includes('Files')) {
        event.preventDefault();
      }
    });
    window.addEventListener('drop', (event) => {
      if (event.dataTransfer && Array.from(event.dataTransfer.types || []).includes('Files')) {
        event.preventDefault();
      }
    });

    const removeBtn = $('#removeFileBtn');
    if (removeBtn) removeBtn.addEventListener('click', clearSelectedFile);
  }

  function bindForm() {
    const form = $('#analyzeForm');
    if (!form) return;
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      if (state.busy || state.demoLoading || !state.selectedFile) return;
      const site = ($('#siteInput').value || '').trim();
      runAnalysis(state.selectedFile, site, { scroll: true });
    });
  }

  function bindAlertFilters() {
    $$('.segment').forEach((button) => {
      button.addEventListener('click', () => {
        const filter = button.dataset.filter;
        if (!filter || filter === state.alertFilter) return;
        state.alertFilter = filter;
        $$('.segment').forEach((other) => {
          const active = other === button;
          other.classList.toggle('is-active', active);
          other.setAttribute('aria-pressed', String(active));
        });
        refreshAlerts().catch(() => showToast('Could not refresh the alert feed.'));
      });
    });
  }

  function bindResize() {
    let timer = null;
    window.addEventListener('resize', () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        if (state.currentAnalysis) drawTimeline(state.currentAnalysis);
      }, 120);
    });
  }

  // ------------------------------------------------------------------- health
  async function loadHealth() {
    const statusEl = $('#engineStatus');
    const textEl = $('#engineStatusText');
    if (statusEl) {
      statusEl.classList.remove('is-offline', 'is-loading');
      statusEl.classList.add('is-loading');
    }
    if (textEl) textEl.textContent = 'Connecting…';

    try {
      const health = await api('/api/health');
      state.health = health;
      const limits = health.limits || {};

      if (limits.supported_extensions) {
        const chip = $('#formatChip');
        if (chip) chip.textContent = limits.supported_extensions.map((ext) => ext.replace('.', '').toUpperCase()).join(' · ');
      }
      if (limits.max_upload_mb && limits.max_duration_s) {
        const hint = $('#uploadHint');
        if (hint) {
          hint.textContent = `or choose a file — up to ${limits.max_upload_mb} MB and ${formatLongDuration(limits.max_duration_s)}`;
        }
      }
      renderDemos(health.demo_clips || []);

      if (health.model_available) {
        if (statusEl) {
          statusEl.classList.remove('is-offline', 'is-loading');
          statusEl.title = 'Detector engine is loaded and ready';
        }
        if (textEl) textEl.textContent = 'Engine ready';
      } else {
        if (statusEl) {
          statusEl.classList.remove('is-loading');
          statusEl.classList.add('is-offline');
          statusEl.title = health.model_error || 'Detector model is not loaded';
        }
        if (textEl) textEl.textContent = 'Model offline';
        showError(
          `Detector offline: ${health.model_error || 'the model is not loaded'}. Run "python scripts/download_model.py" and restart the server.`,
          { scroll: false }
        );
      }
    } catch {
      state.health = null;
      renderDemos([]);
      if (statusEl) {
        statusEl.classList.remove('is-loading');
        statusEl.classList.add('is-offline');
        statusEl.title = 'Cannot reach the local API';
      }
      if (textEl) textEl.textContent = 'API offline';
      showError('Cannot reach the local detector API. Start the server with "uvicorn app.main:app --reload" and reload this page.', { scroll: false });
    }
    syncControls();
  }

  function renderDemos(clips) {
    const wrap = $('#demoButtons');
    if (!wrap) return;
    wrap.replaceChildren();
    if (!clips.length) {
      wrap.append(el('span', { class: 'demo-label', text: 'Demo recordings are unavailable right now.' }));
      return;
    }
    clips.forEach((clip) => {
      const dotClass =
        clip.id === 'gunshot' ? 'dot-critical' : clip.id === 'chainsaw' ? 'dot-high' : clip.id === 'vehicle' ? 'dot-medium' : 'dot-none';
      const button = el(
        'button',
        {
          type: 'button',
          class: 'demo-chip',
          dataset: { demoId: clip.id },
          title: `${clip.description} Expected: ${clip.expected}.`,
          onclick: () => loadDemo(clip, button),
        },
        [el('span', { class: `demo-dot ${dotClass}`, 'aria-hidden': 'true' }), clip.name]
      );
      wrap.append(button);
    });
    syncControls();
  }

  async function loadDemo(clip, button) {
    if (state.busy || state.demoLoading) return;
    state.demoLoading = true;
    button.classList.add('is-loading');
    showError(null);
    syncControls();
    try {
      const response = await fetch(`/demo/${encodeURIComponent(clip.file)}`);
      if (!response.ok) throw new Error('That demo recording could not be loaded.');
      const blob = await response.blob();
      const file = new File([blob], clip.file, { type: blob.type || 'audio/wav' });
      state.selectedFile = file;
      state.selectedSource = 'demo';
      state.lastDemoSite = clip.site;
      const siteInput = $('#siteInput');
      if (siteInput) siteInput.value = clip.site;
      updateSelectedFileUI(file, `Sample clip · ${formatBytes(file.size)} · ${clip.description}`);
      await runAnalysis(file, clip.site, { scroll: true, fromDemo: true });
    } catch (error) {
      showError(error.message || 'Could not load the demo recording.');
    } finally {
      state.demoLoading = false;
      button.classList.remove('is-loading');
      syncControls();
    }
  }

  // ----------------------------------------------------------------- analysis
  async function runAnalysis(file, rawSite, { scroll = false, fromDemo = false } = {}) {
    if (state.busy || (state.demoLoading && !fromDemo)) return;
    showError(null);
    setBusy(true);
    try {
      const form = new FormData();
      form.append('file', file, file.name);
      form.append('site', (rawSite || '').trim().slice(0, 80));
      const analysis = await api('/api/analyses', { method: 'POST', body: form });
      state.currentAnalysis = analysis;
      renderResult(analysis);
      showToast(`Analysis complete: ${analysis.risk_label}.`);
      if (scroll) {
        requestAnimationFrame(() => {
          const result = $('#result');
          if (result) result.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' });
        });
      }
      await refreshDashboard().catch(() => {
        showToast('Analysis saved, but the dashboard could not refresh.');
      });
    } catch (error) {
      showError(error.message || 'Analysis failed. Please try again.');
    } finally {
      setBusy(false);
    }
  }

  async function openAnalysis(analysisId) {
    if (state.busy || state.demoLoading) return;
    try {
      const analysis = await api(`/api/analyses/${encodeURIComponent(analysisId)}`);
      state.currentAnalysis = analysis;
      renderResult(analysis);
      requestAnimationFrame(() => {
        const result = $('#result');
        if (result) result.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' });
      });
    } catch (error) {
      showToast(error.message || 'Could not load that analysis.');
    }
  }

  // ------------------------------------------------------------- render result
  function renderResult(analysis) {
    const container = $('#result');
    if (!container) return;
    container.replaceChildren();
    container.hidden = false;

    const events = Array.isArray(analysis.events) ? analysis.events : [];
    const alerts = Array.isArray(analysis.alerts) ? analysis.alerts : [];
    const riskLevel = analysis.risk_level || 'none';

    const head = el('div', { class: `result-head risk-${riskLevel}` });
    head.append(
      el('div', { class: 'result-head-copy' }, [
        el('p', { class: 'result-kicker' }, ['Analysis complete · ', el('strong', { text: analysis.filename })]),
        el('h3', { class: 'result-title', text: analysis.risk_label }),
        el('p', { class: 'result-summary', text: analysis.risk_summary }),
      ]),
      buildGauge(analysis)
    );

    const meta = el('div', { class: 'result-meta' }, [
      metaChip('Site', analysis.site),
      metaChip('Duration', formatDuration(analysis.duration_s)),
      metaChip(
        'Source',
        `${(Number(analysis.sample_rate_hz) / 1000).toFixed(1)} kHz · ${
          Number(analysis.channels) === 1 ? 'mono' : `${analysis.channels} channels`
        }`
      ),
      metaChip('Analyzed', formatDateTime(analysis.created_at)),
    ]);

    const player = el('div', { class: 'result-player' }, [
      el('audio', {
        controls: true,
        preload: 'metadata',
        src: `/api/analyses/${encodeURIComponent(analysis.id)}/audio`,
        'aria-label': `Play recording ${analysis.filename}`,
      }),
    ]);

    const timelineHead = el('div', { class: 'timeline-head' }, [
      el('span', { class: 'section-label', text: 'Detection timeline' }),
      el('span', { class: 'timeline-hint', text: '0.96 s window · 0.48 s hop' }),
    ]);
    const canvas = el('canvas', {
      id: 'timelineCanvas',
      class: 'timeline-canvas',
      role: 'img',
      'aria-label': `Timeline of ${events.length} detected event${events.length === 1 ? '' : 's'} across ${formatDuration(
        analysis.duration_s
      )}. Details are listed in the events section.`,
    });
    const timeline = el('div', { class: 'timeline-block' }, [timelineHead, canvas, buildTimelineLegend(events)]);

    const columns = el('div', { class: 'result-columns' }, [buildEventsColumn(events), buildAlertsColumn(alerts)]);

    container.append(el('div', { class: 'result-card' }, [head, meta, player, timeline, columns]));
    requestAnimationFrame(() => drawTimeline(analysis));
  }

  function buildGauge(analysis) {
    const score = Math.min(1, Math.max(0, Number(analysis.risk_score) || 0));
    const percent = Math.round(score * 100);
    const label = Number(analysis.alert_count) > 0 ? 'peak alert confidence' : 'peak signal confidence';
    return el(
      'div',
      {
        class: 'risk-gauge',
        style: { '--score': String(percent) },
        role: 'img',
        'aria-label': `${percent} percent ${label}`,
      },
      [el('div', { class: 'risk-gauge-inner' }, [el('strong', { text: `${percent}%` }), el('span', { text: label })])]
    );
  }

  function metaChip(label, value) {
    const display = value === null || value === undefined || value === '' ? '—' : String(value);
    return el('span', { class: 'meta-chip' }, [label, el('strong', { text: display, title: display })]);
  }

  function buildTimelineLegend(events) {
    const categories = Array.from(new Set(events.map((event) => event.category))).sort(
      (left, right) => CATEGORY_ORDER.indexOf(left) - CATEGORY_ORDER.indexOf(right)
    );
    if (!categories.length) {
      return el('div', { class: 'timeline-legend' }, [
        el('span', { class: 'legend-item is-muted', text: 'No events crossed the detection thresholds.' }),
      ]);
    }
    const legend = el('div', { class: 'timeline-legend' });
    categories.forEach((category) => {
      const meta = CATEGORY_META[category] || { label: category, color: '#b7e07a' };
      const hasAlert = events.some((event) => event.category === category && event.alert);
      legend.append(
        el('span', { class: 'legend-item' }, [
          el('span', { class: 'legend-swatch', style: { background: meta.color }, 'aria-hidden': 'true' }),
          `${meta.label}${hasAlert ? ' · alert' : ''}`,
        ])
      );
    });
    return legend;
  }

  function buildEventsColumn(events) {
    const column = el('div', { class: 'result-col' });
    column.append(
      el('h4', { class: 'result-section-title' }, [
        'Detected events',
        el('span', { class: 'count-badge', text: String(events.length) }),
      ])
    );
    if (!events.length) {
      column.append(
        emptyState({
          iconName: 'check',
          title: 'Clean canvas',
          text: 'No acoustic events crossed the detection thresholds for this recording.',
          compact: true,
        })
      );
      return column;
    }
    const list = el('div', { class: 'events-list' });
    events.forEach((event) => {
      const meta = CATEGORY_META[event.category] || { color: '#b7e07a' };
      const percent = Math.round(Math.min(1, Math.max(0, Number(event.confidence) || 0)) * 100);
      list.append(
        el('article', { class: `event-row sev-${event.severity}` }, [
          el('div', { class: 'event-top' }, [
            el('span', { class: 'event-cat' }, [
              el('span', { class: 'event-cat-dot', style: { background: meta.color }, 'aria-hidden': 'true' }),
              event.category_label,
            ]),
            el('span', { class: 'event-time', text: `${formatTimestamp(event.start_s)} – ${formatTimestamp(event.end_s)}` }),
          ]),
          el('div', { class: 'event-main' }, [
            el('span', { class: 'event-label', text: event.label }),
            el('span', {
              class: `event-status${event.alert ? ' is-alert' : ''}`,
              text: event.alert ? 'Alert raised' : 'Below alert threshold',
            }),
          ]),
          el('div', { class: 'event-meter-row' }, [
            el(
              'div',
              {
                class: 'event-meter',
                role: 'progressbar',
                'aria-valuemin': '0',
                'aria-valuemax': '100',
                'aria-valuenow': String(percent),
                'aria-label': `${event.category_label} confidence`,
              },
              [el('div', { class: 'event-meter-fill', style: { width: `${percent}%` } })]
            ),
            el('span', { class: 'event-conf', text: `${percent}%` }),
          ]),
        ])
      );
    });
    column.append(list);
    return column;
  }

  function buildAlertsColumn(alerts) {
    const column = el('div', { class: 'result-col' });
    column.append(
      el('h4', { class: 'result-section-title' }, [
        'Alerts raised',
        el('span', { class: 'count-badge', text: String(alerts.length) }),
      ])
    );
    if (!alerts.length) {
      column.append(
        emptyState({
          iconName: 'info',
          info: true,
          title: 'No alerts raised',
          text: 'No event reached its alert threshold. Review the detected events for context.',
          compact: true,
        })
      );
      return column;
    }
    const list = el('div', { class: 'inline-alerts' });
    alerts.forEach((alert) => {
      const percent = Math.round(Math.min(1, Math.max(0, Number(alert.confidence) || 0)) * 100);
      const severity = SEVERITY_LABEL[alert.severity] || alert.severity;
      list.append(
        el('article', { class: `inline-alert sev-${alert.severity}` }, [
          el('div', { class: 'inline-alert-top' }, [
            el('span', { class: 'inline-alert-title', text: alert.title }),
            el('span', { class: 'inline-alert-sev', text: `${severity} · ${percent}%` }),
          ]),
          el('p', { text: alert.message }),
        ])
      );
    });
    column.append(list);
    return column;
  }

  // --------------------------------------------------------------- timeline
  function drawTimeline(analysis) {
    const canvas = $('#timelineCanvas');
    if (!canvas || !canvas.isConnected) return;
    const context = canvas.getContext('2d');
    if (!context) return;

    const rect = canvas.getBoundingClientRect();
    const width = Math.max(280, Math.round(rect.width || 600));
    const height = 132;
    const pixelRatio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * pixelRatio);
    canvas.height = Math.round(height * pixelRatio);
    context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
    context.clearRect(0, 0, width, height);

    const duration = Math.max(Number(analysis.duration_s) || 0, 0.05);
    const events = Array.isArray(analysis.events) ? analysis.events : [];
    const peaks = Array.isArray(analysis.waveform) && analysis.waveform.length ? analysis.waveform : [0];

    const padX = 4;
    const padTop = 10;
    const padBottom = 24;
    const plotWidth = width - padX * 2;
    const plotHeight = height - padTop - padBottom;
    const middleY = padTop + plotHeight / 2;
    const maxAmplitude = plotHeight / 2 - 3;
    const xFor = (time) => padX + (Math.min(duration, Math.max(0, Number(time) || 0)) / duration) * plotWidth;

    // Center line
    context.strokeStyle = 'rgba(200, 225, 210, 0.08)';
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(padX, middleY + 0.5);
    context.lineTo(padX + plotWidth, middleY + 0.5);
    context.stroke();

    // Grid and time labels
    const intervals = width < 420 ? 4 : 5;
    context.font = '10px "Cascadia Code", Consolas, "Liberation Mono", monospace';
    context.textBaseline = 'top';
    for (let index = 0; index <= intervals; index += 1) {
      const ratio = index / intervals;
      const x = padX + plotWidth * ratio;
      context.strokeStyle = 'rgba(200, 225, 210, 0.06)';
      context.beginPath();
      context.moveTo(Math.round(x) + 0.5, padTop);
      context.lineTo(Math.round(x) + 0.5, padTop + plotHeight);
      context.stroke();
      context.fillStyle = '#6e8277';
      context.textAlign = index === 0 ? 'left' : index === intervals ? 'right' : 'center';
      context.fillText(formatAxisTime(duration * ratio, duration), x, padTop + plotHeight + 8);
    }

    // Event bands
    events.forEach((event) => {
      const startX = xFor(event.start_s);
      const endX = xFor(event.end_s);
      const bandWidth = Math.max(2, endX - startX);
      const color = (CATEGORY_META[event.category] || { color: '#b7e07a' }).color;
      context.save();
      context.fillStyle = hexToRgba(color, event.alert ? 0.11 : 0.055);
      context.fillRect(startX, padTop, bandWidth, plotHeight);
      context.strokeStyle = hexToRgba(color, event.alert ? 0.78 : 0.36);
      context.lineWidth = event.alert ? 1.6 : 1;
      if (!event.alert) context.setLineDash([3, 4]);
      context.beginPath();
      context.moveTo(startX, padTop + 0.5);
      context.lineTo(startX + bandWidth, padTop + 0.5);
      context.stroke();
      context.restore();
    });

    // Mirrored waveform bars, colored where an event is active
    const count = peaks.length;
    const step = plotWidth / count;
    const barWidth = Math.max(1.2, step - Math.min(1.4, step * 0.28));
    for (let index = 0; index < count; index += 1) {
      const timeAtBar = ((index + 0.5) / count) * duration;
      const activeEvent = eventAtTime(events, timeAtBar);
      const amplitude = Math.max(0, Math.min(1, Number(peaks[index]) || 0));
      const barHeight = Math.max(1.4, amplitude * maxAmplitude);
      const x = padX + index * step;
      if (activeEvent) {
        const color = (CATEGORY_META[activeEvent.category] || { color: '#b7e07a' }).color;
        context.fillStyle = hexToRgba(color, 0.95);
      } else {
        context.fillStyle = 'rgba(190, 215, 198, 0.3)';
      }
      context.fillRect(x, middleY - barHeight, barWidth, barHeight * 2);
    }
  }

  function eventAtTime(events, time) {
    let chosen = null;
    for (const event of events) {
      const start = Number(event.start_s);
      const end = Number(event.end_s);
      if (time < start - 1e-6 || time > end + 1e-6) continue;
      if (!chosen) {
        chosen = event;
        continue;
      }
      const rank = SEVERITY_RANK[event.severity] || 0;
      const chosenRank = SEVERITY_RANK[chosen.severity] || 0;
      if (rank > chosenRank || (rank === chosenRank && event.alert && !chosen.alert)) chosen = event;
    }
    return chosen;
  }

  // --------------------------------------------------------------- dashboard
  async function refreshDashboard() {
    const [stats, analyses] = await Promise.all([api('/api/stats'), api('/api/analyses?limit=8')]);
    renderStats(stats);
    renderAnalyses(analyses);
    await refreshAlerts();
  }

  async function refreshAlerts() {
    const statusQuery = state.alertFilter === 'unacknowledged' ? '&status=unacknowledged' : '';
    const alerts = await api(`/api/alerts?limit=20${statusQuery}`);
    renderAlerts(alerts);
  }

  function renderStats(stats) {
    const set = (selector, value) => {
      const node = $(selector);
      if (node) node.textContent = Number(value || 0).toLocaleString();
    };
    set('#statAnalyses', stats.analyses);
    set('#statOpenAlerts', stats.open_alerts);
    set('#statEvents', stats.events);
    set('#statCriticalAlerts', stats.critical_alerts);
  }

  function renderAlerts(alerts) {
    const list = $('#alertsList');
    if (!list) return;
    list.replaceChildren();
    if (!alerts || !alerts.length) {
      const openView = state.alertFilter === 'unacknowledged';
      list.append(
        emptyState({
          iconName: openView ? 'check' : 'info',
          info: !openView,
          title: openView ? 'No open alerts' : 'No alerts yet',
          text: openView
            ? 'Everything has been acknowledged. Switch to “All” to review the history.'
            : 'Analyze a recording or let an ESP8266 field node report a sound event. New alerts will appear here for review.',
        })
      );
      return;
    }
    alerts.forEach((alert) => list.append(buildAlertCard(alert)));
  }

  function buildAlertCard(alert) {
    const acknowledged = alert.status === 'acknowledged';
    const isField = alert.source === 'field';
    const severity = SEVERITY_LABEL[alert.severity] || alert.severity;
    const card = el('article', {
      class: `alert-card sev-${alert.severity}${acknowledged ? ' is-acknowledged' : ''}${isField ? ' source-field' : ''}`,
      dataset: { alertId: alert.id },
    });
    const head = el('div', { class: 'alert-card-head' }, [
      el('span', {
        class: 'alert-sev',
        text: isField ? `Field node · ${severity} alert` : `${severity} alert`,
      }),
      el('time', {
        class: 'alert-time',
        datetime: alert.created_at,
        title: formatDateTime(alert.created_at),
        text: formatRelative(alert.created_at),
      }),
    ]);
    const title = el('h3', { class: 'alert-title', text: alert.title });
    const message = el('p', { class: 'alert-message', text: alert.message });
    const sourceLabel = isField
      ? `ESP8266 · ${alert.device_id || 'field node'}`
      : alert.filename || 'Recording';
    const location = el('div', { class: 'alert-loc' }, [
      el('strong', { text: alert.site || 'Unassigned site', title: alert.site || 'Unassigned site' }),
      el('span', { text: sourceLabel }),
    ]);
    let action;
    if (acknowledged) {
      action = el('span', { class: 'ack-pill' }, [icon('check'), 'Acknowledged']);
    } else {
      action = el(
        'button',
        {
          type: 'button',
          class: 'ack-button',
          'aria-label': `Acknowledge alert: ${alert.title}`,
          onclick: (event) => acknowledgeAlert(alert.id, event.currentTarget),
        },
        ['Acknowledge']
      );
    }
    const actions = [action];
    if (isField && alert.device_id) {
      actions.unshift(
        el(
          'button',
          {
            type: 'button',
            class: 'view-node-button',
            onclick: () => focusFieldDevice(alert.device_id),
          },
          ['View node']
        )
      );
    }
    card.append(
      head,
      title,
      message,
      el('div', { class: 'alert-foot' }, [location, el('div', { class: 'alert-actions' }, actions)])
    );
    return card;
  }

  async function acknowledgeAlert(alertId, button) {
    if (!button || button.disabled) return;
    const original = button.textContent;
    button.disabled = true;
    button.textContent = 'Saving…';
    try {
      await api(`/api/alerts/${encodeURIComponent(alertId)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: 'acknowledged' }),
      });
      showToast('Alert acknowledged.');
      await refreshDashboard();
      if (state.fieldEventsDeviceId) {
        refreshFieldEvents(state.fieldEventsDeviceId).catch(() => {});
      }
    } catch (error) {
      button.disabled = false;
      button.textContent = original;
      showToast(error.message || 'Could not acknowledge the alert.');
    }
  }

  // --------------------------------------------------------------- field node
  function selectedFieldDevice() {
    return state.fieldDevices.find((device) => device.device_id === state.fieldSelectedDeviceId) || null;
  }

  async function refreshFieldDevices({ initial = false } = {}) {
    const devices = await api('/api/esp/devices');
    const list = Array.isArray(devices) ? devices : [];
    const previousCounts = state.fieldEventCounts;
    const nextCounts = {};
    list.forEach((device) => {
      nextCounts[device.device_id] = Number(device.event_count) || 0;
    });
    const hasNewEvent =
      !initial &&
      previousCounts !== null &&
      list.some((device) => (Number(device.event_count) || 0) > (Number(previousCounts[device.device_id]) || 0));
    state.fieldDevices = list;
    state.fieldEventCounts = nextCounts;

    if (list.length) {
      if (!state.fieldSelectedDeviceId || !list.some((device) => device.device_id === state.fieldSelectedDeviceId)) {
        const preferred = list.find((device) => device.online) || list[0];
        state.fieldSelectedDeviceId = preferred.device_id;
        state.fieldEventsDeviceId = null;
      }
    } else {
      state.fieldSelectedDeviceId = null;
      state.fieldEventsDeviceId = null;
      state.fieldEvents = [];
    }

    renderFieldDevices();
    const selected = selectedFieldDevice();
    if (selected && (state.fieldEventsDeviceId !== selected.device_id || hasNewEvent || initial)) {
      await refreshFieldEvents(selected.device_id);
    } else if (!selected) {
      renderFieldEvents();
    }
    if (hasNewEvent) {
      showToast('New field sensor event received.');
      await refreshDashboard();
    }
  }

  function renderFieldDevices() {
    const empty = $('#fieldEmpty');
    const content = $('#fieldContent');
    const pill = $('#fieldStatusPill');
    const statusText = $('#fieldStatusText');
    const select = $('#fieldDeviceSelect');
    const devices = state.fieldDevices || [];
    if (!empty || !content || !pill || !statusText || !select) return;

    if (!devices.length) {
      empty.hidden = false;
      content.hidden = true;
      pill.classList.remove('is-ready', 'is-offline');
      statusText.textContent = 'Looking for nodes…';
      return;
    }

    empty.hidden = true;
    content.hidden = false;
    const onlineCount = devices.filter((device) => device.online).length;
    pill.classList.toggle('is-ready', onlineCount > 0);
    pill.classList.toggle('is-offline', onlineCount === 0);
    statusText.textContent = onlineCount > 0
      ? `${onlineCount} of ${devices.length} node${devices.length === 1 ? '' : 's'} online`
      : `${devices.length} node${devices.length === 1 ? '' : 's'} offline`;

    select.replaceChildren(
      ...devices.map((device) =>
        el(
          'option',
          { value: device.device_id },
          [`${device.device_id} · ${device.site}${device.online ? '' : ' (offline)'}`]
        )
      )
    );
    select.value = state.fieldSelectedDeviceId || devices[0].device_id;

    const device = selectedFieldDevice() || devices[0];
    const siteLabel = $('#fieldSelectedSite');
    if (siteLabel) siteLabel.textContent = device.site || 'Unassigned site';

    const setText = (selector, value) => {
      const node = $(selector);
      if (node) node.textContent = value === null || value === undefined || value === '' ? '—' : String(value);
    };

    const soundPercent = Math.max(0, Math.min(100, Number(device.sound_percent) || 0));
    const threshold = Number(device.threshold_percent);
    const hasThreshold = Number.isFinite(threshold) && threshold > 0;
    setText('#fieldSoundValue', `${Math.round(soundPercent)}%`);
    const raw = device.sound_raw === null || device.sound_raw === undefined ? 0 : Number(device.sound_raw);
    setText('#fieldSoundRaw', `Raw swing ${raw} / 1023`);
    const meterFill = $('#fieldMeterFill');
    if (meterFill) {
      meterFill.style.width = `${soundPercent}%`;
      meterFill.classList.toggle(
        'is-active',
        Boolean(device.sound_detected) || (hasThreshold && soundPercent >= threshold)
      );
    }
    const meterThreshold = $('#fieldMeterThreshold');
    if (meterThreshold) {
      meterThreshold.hidden = !hasThreshold;
      if (hasThreshold) {
        meterThreshold.style.left = `${Math.max(0, Math.min(100, threshold))}%`;
        meterThreshold.title = `Analog trigger at ${Math.round(threshold)}%`;
      }
    }
    setText(
      '#fieldThresholdNote',
      hasThreshold ? `Analog trigger ${Math.round(threshold)}%` : 'Digital comparator trigger'
    );
    const soundBadge = $('#fieldSoundBadge');
    if (soundBadge) {
      const active = Boolean(device.sound_detected);
      soundBadge.textContent = active ? 'Sound detected' : device.buzzer_on ? 'Buzzer active' : 'Listening';
      soundBadge.className = `field-badge${active ? ' is-alert' : device.buzzer_on ? ' is-warn' : ''}`;
    }
    setText('#fieldBuzzerState', device.buzzer_on ? 'Sounding now' : 'Idle · beeps on event');
    const buzzerButton = $('#fieldBuzzerBtn');
    if (buzzerButton) {
      const pending = Number(device.pending_commands) || 0;
      buzzerButton.disabled = !device.online;
      buzzerButton.textContent = !device.online
        ? 'Node offline'
        : pending > 0
          ? `Queued (${pending})`
          : 'Test buzzer';
    }

    const gps = device.gps || {};
    const hasFix =
      Boolean(gps.fix) &&
      gps.latitude !== null &&
      gps.latitude !== undefined &&
      gps.longitude !== null &&
      gps.longitude !== undefined &&
      Number.isFinite(Number(gps.latitude)) &&
      Number.isFinite(Number(gps.longitude));
    const gpsBadge = $('#fieldGpsBadge');
    if (gpsBadge) {
      gpsBadge.textContent = hasFix ? 'GPS fix' : 'No fix';
      gpsBadge.className = `field-badge${hasFix ? ' is-good' : ''}`;
    }
    const coords = $('#fieldGpsCoords');
    const gpsLink = $('#fieldGpsLink');
    const gpsHint = $('#fieldGpsHint');
    if (hasFix) {
      const latitude = Number(gps.latitude);
      const longitude = Number(gps.longitude);
      if (coords) coords.textContent = `${latitude.toFixed(5)}, ${longitude.toFixed(5)}`;
      if (gpsLink) {
        gpsLink.hidden = false;
        gpsLink.href = `https://www.openstreetmap.org/?mlat=${encodeURIComponent(latitude)}&mlon=${encodeURIComponent(longitude)}#map=16/${latitude}/${longitude}`;
      }
      if (gpsHint) gpsHint.textContent = 'Approximate receiver position reported by the node. Treat as a search area, not an exact target.';
    } else {
      if (coords) coords.textContent = 'Waiting for satellite lock';
      if (gpsLink) gpsLink.hidden = true;
      if (gpsHint) gpsHint.textContent = 'Place the GPS antenna with a clear view of the sky. Coordinates are only trusted when the module reports a fix.';
    }
    setText('#fieldGpsSats', gps.satellites === null || gps.satellites === undefined ? '—' : gps.satellites);
    setText('#fieldGpsHdop', gps.hdop === null || gps.hdop === undefined ? '—' : Number(gps.hdop).toFixed(1));
    setText('#fieldGpsAltitude', hasFix && gps.altitude_m !== null && gps.altitude_m !== undefined
      ? `${Math.round(Number(gps.altitude_m))} m`
      : '—');
    setText('#fieldGpsAge', hasFix && gps.age_ms !== null && gps.age_ms !== undefined
      ? `${Math.max(0, Math.round(Number(gps.age_ms) / 1000))} s`
      : '—');

    const nodeBadge = $('#fieldNodeBadge');
    if (nodeBadge) {
      nodeBadge.textContent = device.online ? 'Online' : 'Offline';
      nodeBadge.className = `field-badge${device.online ? ' is-good' : ' is-offline'}`;
    }
    setText('#fieldNodeId', device.device_id);
    setText('#fieldNodeFirmware', device.firmware_version || '—');
    setText('#fieldNodeIp', device.ip || '—');
    setText('#fieldNodeRssi', device.rssi_dbm === null || device.rssi_dbm === undefined ? '—' : `${device.rssi_dbm} dBm`);
    setText('#fieldNodeUptime', device.uptime_ms === null || device.uptime_ms === undefined ? '—' : formatUptime(device.uptime_ms));
    setText('#fieldNodeHeap', device.free_heap === null || device.free_heap === undefined ? '—' : formatBytes(device.free_heap));
    setText('#fieldNodeLastSeen', formatRelative(device.last_seen_at));
    const lastSeen = $('#fieldNodeLastSeen');
    if (lastSeen) lastSeen.title = formatDateTime(device.last_seen_at);
    setText('#fieldNodeEvents', String(Number(device.event_count) || 0));
  }

  async function refreshFieldEvents(deviceId) {
    const events = await api(`/api/esp/events?limit=12&device_id=${encodeURIComponent(deviceId)}`);
    if (state.fieldSelectedDeviceId !== deviceId) return;
    state.fieldEvents = Array.isArray(events) ? events : [];
    state.fieldEventsDeviceId = deviceId;
    renderFieldEvents();
  }

  function renderFieldEvents() {
    const container = $('#fieldEvents');
    if (!container) return;
    container.replaceChildren();
    const events = state.fieldEvents || [];
    const countBadge = $('#fieldEventCount');
    if (countBadge) countBadge.textContent = `${events.length} event${events.length === 1 ? '' : 's'}`;
    if (!events.length) {
      container.append(
        emptyState({
          iconName: 'wave',
          info: true,
          title: 'No sensor events yet',
          text: 'Trigger the LM393 sound sensor or run scripts/simulate_esp8266.py to test the laptop pipeline.',
          compact: true,
        })
      );
      return;
    }
    events.forEach((event) => {
      const gps = event.gps || {};
      const hasFix =
        Boolean(gps.fix) &&
        gps.latitude !== null &&
        gps.latitude !== undefined &&
        gps.longitude !== null &&
        gps.longitude !== undefined;
      const alert = event.alert || {};
      const severity = SEVERITY_LABEL[event.severity] || event.severity || 'Field';
      const gpsText = hasFix
        ? `GPS ${Number(gps.latitude).toFixed(5)}, ${Number(gps.longitude).toFixed(5)} · ${gps.satellites ?? 0} sats`
        : 'GPS fix unavailable';
      const metaParts = [
        `Sound ${Math.round(Number(event.sound_percent) || 0)}%`,
        `Peak ${event.peak_raw ?? '—'} / 1023`,
        gpsText,
        alert.status === 'acknowledged' ? 'Alert acknowledged' : 'Alert open',
      ];
      container.append(
        el('article', { class: `field-event sev-${event.severity || 'medium'}` }, [
          el('div', { class: 'field-event-head' }, [
            el('div', { class: 'field-event-title-wrap' }, [
              el('span', { class: 'field-event-sev', text: `${severity} field event` }),
              el('h4', { text: event.title || 'Field sound event' }),
            ]),
            el('time', {
              class: 'field-event-time',
              datetime: event.created_at,
              title: formatDateTime(event.created_at),
              text: formatRelative(event.created_at),
            }),
          ]),
          el('p', { class: 'field-event-message', text: event.message || '' }),
          el(
            'div',
            { class: 'field-event-meta' },
            metaParts.map((text) => el('span', { text }))
          ),
        ])
      );
    });
  }

  async function queueFieldBuzzer(deviceId, button) {
    if (!button || button.disabled) return;
    const original = button.textContent;
    button.disabled = true;
    button.textContent = 'Queueing…';
    try {
      const result = await api(`/api/esp/devices/${encodeURIComponent(deviceId)}/buzzer`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ duration_ms: 1000 }),
      });
      showToast(`Buzzer pulse queued (${result.duration_ms} ms). It plays on the node's next check-in.`);
      await refreshFieldDevices({ initial: true });
    } catch (error) {
      button.disabled = false;
      button.textContent = original;
      showToast(error.message || 'Could not queue the buzzer test.');
    }
  }

  async function focusFieldDevice(deviceId) {
    try {
      if (!state.fieldDevices.some((device) => device.device_id === deviceId)) {
        await refreshFieldDevices({ initial: true });
      }
      if (state.fieldDevices.some((device) => device.device_id === deviceId)) {
        state.fieldSelectedDeviceId = deviceId;
        state.fieldEventsDeviceId = null;
        renderFieldDevices();
        await refreshFieldEvents(deviceId);
      }
    } catch {
      // Still scroll to the panel even if the refresh failed.
    }
    const panel = $('#field');
    if (panel) panel.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'start' });
  }

  function bindFieldControls() {
    const select = $('#fieldDeviceSelect');
    if (select) {
      select.addEventListener('change', () => {
        const deviceId = select.value;
        if (!deviceId) return;
        state.fieldSelectedDeviceId = deviceId;
        state.fieldEventsDeviceId = null;
        renderFieldDevices();
        refreshFieldEvents(deviceId).catch(() => showToast('Could not load field sensor events.'));
      });
    }
    const buzzerButton = $('#fieldBuzzerBtn');
    if (buzzerButton) {
      buzzerButton.addEventListener('click', () => {
        const device = selectedFieldDevice();
        if (!device || !device.online) return;
        queueFieldBuzzer(device.device_id, buzzerButton);
      });
    }
  }

  function startFieldPolling() {
    if (state.fieldPollTimer) return;
    state.fieldPollTimer = window.setInterval(() => {
      if (document.hidden) return;
      refreshFieldDevices().catch(() => {});
    }, 4000);
  }

  function renderAnalyses(analyses) {
    const tbody = $('#recentBody');
    if (!tbody) return;
    tbody.replaceChildren();
    if (!analyses || !analyses.length) {
      tbody.append(
        el('tr', { class: 'empty-row' }, [
          el('td', { colspan: '6' }, [
            emptyState({
              iconName: 'wave',
              info: true,
              title: 'No recordings analyzed yet',
              text: 'Upload a field recording or run a sample above. Completed analyses will appear here.',
              compact: true,
            }),
          ]),
        ])
      );
      return;
    }
    analyses.forEach((analysis) => {
      const alertCount = Number(analysis.alert_count) || 0;
      const modelName = analysis.model_info && analysis.model_info.name ? analysis.model_info.name : 'YAMNet';
      const fileButton = el(
        'button',
        {
          type: 'button',
          class: 'row-open',
          title: `Open analysis of ${analysis.filename}`,
          onclick: () => openAnalysis(analysis.id),
        },
        [icon('wave'), el('span', { text: analysis.filename })]
      );
      const fileMeta = el('span', {
        class: 'row-file-meta',
        text: `${formatDuration(analysis.duration_s)} · ${Number(analysis.event_count) || 0} event${
          Number(analysis.event_count) === 1 ? '' : 's'
        } · ${modelName}`,
      });
      const riskPill = el('span', {
        class: `risk-pill risk-${analysis.risk_level}`,
        text: RISK_SHORT[analysis.risk_level] || analysis.risk_level,
      });
      const alertsCell = el('span', {
        class: `row-alerts-count ${alertCount > 0 ? 'has-alerts' : 'no-alerts'}`,
        text: alertCount > 0 ? `${alertCount} alert${alertCount === 1 ? '' : 's'}` : 'No alerts',
      });
      tbody.append(
        el('tr', {}, [
          el('td', {}, [fileButton, fileMeta]),
          el('td', { text: analysis.site }),
          el('td', { text: formatDateTime(analysis.created_at) }),
          el('td', {}, [riskPill]),
          el('td', {}, [alertsCell]),
          el('td', { class: 'row-action', text: 'View →' }),
        ])
      );
    });
  }

  // --------------------------------------------------------------------- init
  function init() {
    buildHeroBars();
    bindUpload();
    bindForm();
    bindAlertFilters();
    bindFieldControls();
    bindResize();
    syncControls();

    loadHealth().finally(() => {
      refreshDashboard().catch(() => {
        showToast('Could not refresh the dashboard. Check that the local server is running.');
      });
      refreshFieldDevices({ initial: true }).catch(() => {
        showToast('Could not refresh field node status.');
      });
      startFieldPolling();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
