/* HORIZON INTEL · 前沿科技情报台 — 前端应用（原生 JS，无外部依赖）
 * 数据来自 dist/data/：
 *   data/index.json                日期 / 信源 / 轨道元数据
 *   data/daily/YYYY-MM-DD.json     当日事件簇信号（今日速览、搜索、深链抽屉）
 *   data/entities.json             实体账本（实体账本时间线）
 *   data/weekly/index.json + YYYY-Www.json  每周复盘、新源候选、探索雷达
 *   data/health.json               各源抓取健康与运行记录
 */
(function () {
  'use strict';

  var TRACKS = {
    A: { name: '宏观共识', label: 'A轨 · 宏观共识', code: 'MACRO CONSENSUS' },
    B: { name: '早期信号', label: 'B轨 · 早期信号', code: 'EARLY SIGNAL' },
    C: { name: '奇点探索', label: 'C轨 · 奇点探索', code: 'MOONSHOT' }
  };
  var TRACK_ORDER = ['A', 'B', 'C'];
  var MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'];
  var ENTITY_COLLAPSED_LIMIT = 12;
  var DAILY_COLLAPSED_EXTRA = 4;
  var TIMELINE_COLLAPSED_LIMIT = 4;
  var RADAR_CANDIDATE_LIMIT = 6;

  var state = {
    index: null,
    dates: [],
    daily: {},
    allLoaded: false,
    entities: null,
    weeklyIndex: null,
    weekly: {},
    health: null,
    date: null,
    track: 'all',
    activeEntity: null,
    entityQuery: '',
    entityExpanded: false,
    dailyExpanded: false,
    entityTimelineExpanded: false,
    radarCandidatesExpanded: false,
    activeWeek: null,
    currentSignal: null
  };

  function $(id) { return document.getElementById(id); }

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }

  function fmtDateDot(value) {
    return value ? String(value).slice(0, 10).replace(/-/g, '.') : '—';
  }

  function fmtDateTime(value) {
    if (!value) return '';
    return String(value).replace('T', ' ').slice(0, 16);
  }

  function fmtNavDate(value) {
    if (!value) return '';
    var parts = String(value).slice(0, 10).split('-');
    if (parts.length !== 3) return value;
    var month = MONTHS[parseInt(parts[1], 10) - 1] || parts[1];
    return month + ' ' + parts[2] + ', ' + parts[0];
  }

  function trackOf(record) {
    var base = TRACKS[record.track] || { name: record.track_name || record.track || '', label: (record.track || '') + '轨', code: '' };
    return base;
  }

  function trackName(code) {
    return (TRACKS[code] && TRACKS[code].name) || code || '';
  }

  function pad2(value) {
    var text = String(value == null ? '' : value);
    return text.length < 2 ? ('0' + text) : text;
  }

  function getJSON(url) {
    return fetch(url, { cache: 'no-store' }).then(function (resp) {
      if (!resp.ok) throw new Error('加载失败：' + url + '（HTTP ' + resp.status + '）');
      return resp.json();
    });
  }

  /* ---------- 数据加载 ---------- */

  function loadDaily(date) {
    if (state.daily[date]) return Promise.resolve(state.daily[date]);
    return getJSON('data/daily/' + encodeURIComponent(date) + '.json').then(function (payload) {
      var records = (payload && payload.records) || [];
      records.sort(function (a, b) { return (a.rank || 99) - (b.rank || 99); });
      state.daily[date] = records;
      return records;
    });
  }

  function ensureAllDaily() {
    if (state.allLoaded) return Promise.resolve();
    var pending = (state.index.dates || []).filter(function (date) { return !state.daily[date]; });
    return Promise.all(pending.map(loadDaily)).then(function () { state.allLoaded = true; });
  }

  function allSignals() {
    var out = [];
    (state.index.dates || []).forEach(function (date) {
      (state.daily[date] || []).forEach(function (record) { out.push(record); });
    });
    return out;
  }

  function loadWeek(weekKey) {
    if (state.weekly[weekKey]) return Promise.resolve(state.weekly[weekKey]);
    return getJSON('data/weekly/' + encodeURIComponent(weekKey) + '.json').then(function (report) {
      state.weekly[weekKey] = report;
      return report;
    });
  }

  /* ---------- Hero ---------- */

  function renderHero() {
    var latest = state.index.latest;
    var records = (latest && state.daily[latest]) || [];
    var lead = records[0];
    var days = (state.index.dates || []).length;
    var issueNo = String(days).padStart(3, '0');

    var navDate = $('nav-date');
    if (navDate) navDate.textContent = fmtNavDate(latest) + ' · ISSUE #' + issueNo;
    var heroIssue = $('hero-issue');
    if (heroIssue) heroIssue.textContent = 'ISSUE NO. ' + issueNo + ' · ' + fmtDateDot(latest);
    var heroDesc = $('hero-desc');
    if (heroDesc) heroDesc.textContent = lead ? ('今日首要观测：' + lead.headline + '。' + lead.fact) : '今日暂无新信号，等待下一轮抓取。';
    var cta = $('hero-cta');
    if (cta) cta.textContent = '开始探索今日 ' + records.length + ' 条核心情报 →';

    var feedCount = ((state.index.feeds) || []).length;
    var entityCount = state.entities && state.entities.entities ? state.entities.entities.length : 0;
    var stats = $('hero-stats');
    if (stats) stats.textContent = '今日 ' + records.length + ' 条核心信号已聚类 · ' + feedCount + ' 个全球信源协同追踪 · ' + entityCount + ' 个实体入账';

    var footerMeta = $('footer-meta');
    if (footerMeta) footerMeta.textContent = '构建于 ' + fmtDateTime(state.index.generated_at) + ' · 数据自动生成';
  }

  /* ---------- 今日速览 ---------- */

  function entityTagsHTML(record) {
    return (record.entities || []).map(function (name) {
      return '<span class="entity-tag">' + esc(name) + '</span>';
    }).join('');
  }

  function relationHint(record) {
    var seen = [];
    (record.links || []).forEach(function (link) {
      var relation = link.relation || '原始';
      if (seen.indexOf(relation) === -1) seen.push(relation);
    });
    return seen.map(function (relation) { return '[' + relation + ']'; }).join(' ');
  }

  function leadCardHTML(record) {
    var track = trackOf(record);
    return '<article class="cosmic-glass cosmic-glass-interactive lead-card signal-card" data-open-signal="' + esc(record.id) + '" data-date="' + esc(record.date || state.date) + '">' +
      '<div class="lead-meta-row">' +
        '<div>' + esc(pad2(record.rank || 1)) + ' / ' + esc(track.label) + ' · ' + esc(track.code) +
          (record.wildcard ? ' <span class="wildcard-chip">🛸 奇点信号</span>' : '') + '</div>' +
        '<div class="muted">' + ((record.links || []).length) + ' 篇关联报道 · ' + esc(fmtDateDot(record.date || state.date)) + '</div>' +
      '</div>' +
      '<h3 class="lead-title">' + esc(record.headline || record.original_title) + '</h3>' +
      '<p class="lead-fact">' + esc(record.fact) + '</p>' +
      '<div class="lead-footer">' +
        '<div class="entity-tags">' + entityTagsHTML(record) +
          (relationHint(record) ? '<span class="relation-hint">' + esc(relationHint(record)) + '</span>' : '') + '</div>' +
        '<span class="read-more editorial-underline">阅读完整事件簇 →</span>' +
      '</div>' +
    '</article>';
  }

  function storyCardHTML(record) {
    var track = trackOf(record);
    return '<article class="cosmic-glass cosmic-glass-interactive story-card signal-card" data-open-signal="' + esc(record.id) + '" data-date="' + esc(record.date || state.date) + '">' +
      '<div>' +
        '<div class="story-meta-row">' +
          '<span>' + esc(pad2(record.rank || 1)) + ' / ' + esc(track.label) +
            (record.wildcard ? ' <span class="wildcard-chip">🛸</span>' : '') + '</span>' +
          '<span class="muted">' + ((record.links || []).length) + ' 篇信源</span>' +
        '</div>' +
        '<h3 class="story-title">' + esc(record.headline || record.original_title) + '</h3>' +
        '<p class="story-fact">' + esc(record.fact) + '</p>' +
      '</div>' +
      '<div class="story-footer">' +
        '<div class="story-entities">' + esc((record.entities || []).join(' · ') || '—') + '</div>' +
        '<span class="read-more editorial-underline">展开简报 →</span>' +
      '</div>' +
    '</article>';
  }

  function renderDaily() {
    var dates = state.index.dates || [];
    var dateSelect = $('date-select');
    var filtersEl = $('track-filters');
    var leadSlot = $('lead-story-slot');
    var gridSlot = $('stories-grid');
    if (!dateSelect || !filtersEl || !leadSlot || !gridSlot) return;

    if (!dates.length) {
      dateSelect.innerHTML = '';
      filtersEl.innerHTML = '';
      leadSlot.innerHTML = '<div class="cosmic-glass glass-empty">暂无日报数据：先运行 python -m src.main 生成一期，再部署。</div>';
      gridSlot.innerHTML = '';
      return;
    }

    var date = state.date && dates.indexOf(state.date) !== -1 ? state.date : state.index.latest;
    state.date = date;
    var records = state.daily[date] || [];
    if (!state.daily[date]) {
      loadDaily(date).then(function () { renderDaily(); });
    }

    dateSelect.innerHTML = dates.map(function (d) {
      return '<option value="' + esc(d) + '"' + (d === date ? ' selected' : '') + '>' + esc(d) + '</option>';
    }).join('');

    var counts = { all: records.length, A: 0, B: 0, C: 0 };
    records.forEach(function (record) { counts[record.track] = (counts[record.track] || 0) + 1; });
    var pills = [{ key: 'all', label: '全部' }].concat(TRACK_ORDER.map(function (code) {
      return { key: code, label: TRACKS[code].label };
    }));
    filtersEl.innerHTML = pills.map(function (pill) {
      var active = state.track === pill.key;
      return '<button type="button" class="track-pill' + (active ? ' active' : '') + '" data-track="' + esc(pill.key) + '" role="tab" aria-selected="' + (active ? 'true' : 'false') + '">' +
        esc(pill.label) + ' (' + (counts[pill.key] || 0) + ')</button>';
    }).join('');

    var list = state.track === 'all' ? records : records.filter(function (record) { return record.track === state.track; });
    var toggleRow = $('daily-toggle-row');
    if (!list.length) {
      leadSlot.innerHTML = '<div class="cosmic-glass glass-empty">当前轨道当日暂无信号。</div>';
      gridSlot.innerHTML = '';
      if (toggleRow) toggleRow.innerHTML = '';
      return;
    }
    var rest = list.slice(1);
    var collapsible = rest.length > DAILY_COLLAPSED_EXTRA;
    var visibleRest = rest;
    if (collapsible && !state.dailyExpanded) visibleRest = rest.slice(0, DAILY_COLLAPSED_EXTRA);
    leadSlot.innerHTML = leadCardHTML(list[0]);
    gridSlot.innerHTML = visibleRest.map(storyCardHTML).join('');
    if (toggleRow) {
      if (collapsible) {
        toggleRow.innerHTML = '<button type="button" class="fold-toggle" data-toggle-daily aria-expanded="' + (state.dailyExpanded ? 'true' : 'false') + '">' +
          (state.dailyExpanded ? '收起更多信号 <span class="fold-tri">▲</span>' : '展开其余 ' + (rest.length - DAILY_COLLAPSED_EXTRA) + ' 条信号 <span class="fold-tri">▼</span>') +
          '</button>';
      } else {
        toggleRow.innerHTML = '';
      }
    }
  }

  /* ---------- 实体账本 ---------- */

  function filteredEntities() {
    var all = (state.entities && state.entities.entities) || [];
    var query = state.entityQuery.toLowerCase();
    if (!query) return all;
    return all.filter(function (entity) {
      if (String(entity.name).toLowerCase().indexOf(query) !== -1) return true;
      return (entity.aliases || []).some(function (alias) {
        return String(alias).toLowerCase().indexOf(query) !== -1;
      });
    });
  }

  function renderEntityTabs() {
    var tabsEl = $('entity-tabs');
    var toggleRow = $('entity-toggle-row');
    var timelineEl = $('entity-timeline-list');
    if (!tabsEl || !timelineEl) return;
    var all = (state.entities && state.entities.entities) || [];
    if (!all.length) {
      tabsEl.innerHTML = '';
      if (toggleRow) toggleRow.innerHTML = '';
      timelineEl.innerHTML = '<div class="cosmic-glass glass-empty">实体账本为空：运行一期日报后，系统会从信号中抽取规范实体并记入 data/entities.json。</div>';
      return;
    }
    var filtered = filteredEntities();
    if (!filtered.length) {
      tabsEl.innerHTML = '<p class="radar-empty">没有匹配「' + esc(state.entityQuery) + '」的实体。</p>';
      if (toggleRow) toggleRow.innerHTML = '';
      timelineEl.innerHTML = '';
      return;
    }
    if (!state.activeEntity || !filtered.some(function (entity) { return entity.name === state.activeEntity; })) {
      state.activeEntity = filtered[0].name;
    }

    var queryActive = state.entityQuery.length > 0;
    var collapsible = !queryActive && filtered.length > ENTITY_COLLAPSED_LIMIT;
    var visible = filtered;
    if (collapsible && !state.entityExpanded) {
      visible = filtered.slice(0, ENTITY_COLLAPSED_LIMIT);
      // 确保当前选中的实体在折叠状态下也可见（例如从周报高频实体跳转过来）
      if (!visible.some(function (entity) { return entity.name === state.activeEntity; })) {
        var activeEntity = filtered.filter(function (entity) { return entity.name === state.activeEntity; })[0];
        if (activeEntity) visible = visible.slice(0, ENTITY_COLLAPSED_LIMIT - 1).concat([activeEntity]);
      }
    }

    tabsEl.innerHTML = visible.map(function (entity) {
      var active = entity.name === state.activeEntity;
      return '<button type="button" class="track-pill' + (active ? ' active' : '') + '" data-entity-tab="' + esc(entity.name) + '">' +
        esc(entity.name) + '<span class="pill-count">' + esc(entity.mention_count) + '</span></button>';
    }).join('');
    tabsEl.classList.toggle('is-expanded', collapsible && state.entityExpanded);

    if (toggleRow) {
      if (collapsible) {
        toggleRow.innerHTML =
          '<button type="button" class="entity-toggle" data-toggle-entities aria-expanded="' + (state.entityExpanded ? 'true' : 'false') + '">' +
            (state.entityExpanded
              ? '收起实体列表 <span class="entity-toggle-tri">▲</span>'
              : '展开全部 ' + filtered.length + ' 个实体 <span class="entity-toggle-tri">▼</span>') +
          '</button>';
      } else {
        toggleRow.innerHTML = '';
      }
    }
    renderEntityTimeline();
  }

  function renderEntityTimeline() {
    var timelineEl = $('entity-timeline-list');
    if (!timelineEl) return;
    var all = (state.entities && state.entities.entities) || [];
    var entity = all.filter(function (item) { return item.name === state.activeEntity; })[0];
    if (!entity) {
      timelineEl.innerHTML = '';
      return;
    }
    var history = (entity.history || []).slice().sort(function (a, b) {
      return String(b.date).localeCompare(String(a.date));
    });
    if (!history.length) {
      timelineEl.innerHTML = '<div class="cosmic-glass glass-empty">该实体暂无历史记录。</div>';
      return;
    }
    var timelineCollapsible = history.length > TIMELINE_COLLAPSED_LIMIT;
    var visibleHistory = timelineCollapsible && !state.entityTimelineExpanded ? history.slice(0, TIMELINE_COLLAPSED_LIMIT) : history;
    var timelineHTML = visibleHistory.map(function (entry, index) {
      var titleHtml = entry.url
        ? '<a class="timeline-title" href="' + esc(entry.url) + '" target="_blank" rel="noopener noreferrer">' + esc(entry.headline) + '</a>'
        : '<h3 class="timeline-title">' + esc(entry.headline) + '</h3>';
      return '<article class="cosmic-glass timeline-card">' +
        '<div class="timeline-meta-row"><span>' + esc(fmtDateDot(entry.date)) + '</span>' +
          '<span class="muted">NODE ' + pad2(history.length - index) + ' · ' + esc(trackName(entry.track)) + '</span></div>' +
        titleHtml +
        (entry.fact ? '<p class="timeline-fact">' + esc(entry.fact) + '</p>' : '') +
        '</article>';
    }).join('');
    if (timelineCollapsible) {
      timelineHTML += '<button type="button" class="fold-toggle" data-toggle-timeline aria-expanded="' + (state.entityTimelineExpanded ? 'true' : 'false') + '">' +
        (state.entityTimelineExpanded
          ? '收起时间线 <span class="fold-tri">▲</span>'
          : '展开全部 ' + history.length + ' 条时间线 <span class="fold-tri">▼</span>') +
        '</button>';
    }
    timelineEl.innerHTML = timelineHTML;
  }

  /* ---------- 每周复盘 ---------- */

  function renderWeekly() {
    var weekSelect = $('week-select');
    var content = $('weekly-content');
    if (!weekSelect || !content) return Promise.resolve();
    var weeks = (state.weeklyIndex && state.weeklyIndex.weeks) || [];
    if (!weeks.length) {
      weekSelect.innerHTML = '';
      weekSelect.disabled = true;
      content.innerHTML = '<div class="cosmic-glass glass-empty">暂无周报：有日报数据后会按 ISO 周自动生成复盘、新源候选与探索雷达。</div>';
      return Promise.resolve();
    }
    var active = state.activeWeek && weeks.some(function (week) { return week.week === state.activeWeek; }) ? state.activeWeek : weeks[0].week;
    state.activeWeek = active;
    weekSelect.disabled = false;
    weekSelect.innerHTML = weeks.map(function (week) {
      return '<option value="' + esc(week.week) + '"' + (week.week === active ? ' selected' : '') + '>' +
        esc(week.week) + '（' + esc(week.week_start) + ' ~ ' + esc(week.week_end) + '）</option>';
    }).join('');
    return loadWeek(active).then(function (report) {
      renderWeeklyContent(report);
    }).catch(function (err) {
      content.innerHTML = '<div class="cosmic-glass glass-empty">周报加载失败：' + esc(err && err.message ? err.message : err) + '</div>';
    });
  }

  function renderWeeklyContent(report) {
    var content = $('weekly-content');
    if (!content) return;
    var highlights = (report.highlights || []).slice(0, 3);
    var highlightHTML = highlights.map(function (item, index) {
      var track = trackOf(item);
      var kicker = index === 0 ? '01 / 升温叙事 · MOMENTUM' : pad2(index + 1) + ' / 亮点信号 · HIGHLIGHT';
      var titleHtml = item.url
        ? '<a class="highlight-title" href="' + esc(item.url) + '" target="_blank" rel="noopener noreferrer">' + esc(item.headline) + '</a>'
        : '<h3 class="highlight-title">' + esc(item.headline) + '</h3>';
      return '<div class="highlight-block">' +
        '<div class="highlight-kicker">' + kicker + '</div>' +
        titleHtml +
        '<p class="highlight-fact">' + esc(item.fact) + '</p>' +
        '<div class="highlight-meta">' + esc(fmtDateDot(item.date)) + ' · ' + esc(track.label) + (item.wildcard ? ' · 🛸 奇点信号' : '') + '</div>' +
        '</div>';
    }).join('');

    var domains = report.new_domain_candidates || [];
    var domainHTML = domains.length
      ? domains.map(function (item) {
          return '<div class="candidate-row">' +
            '<div class="candidate-main">' +
              '<div><span class="candidate-name">' + esc(item.domain) + '</span>' +
                '<span class="candidate-meta">本周被引 ' + esc(item.count) + ' 次</span></div>' +
              (item.example_url
                ? '<p class="candidate-desc"><a class="editorial-underline" href="' + esc(item.example_url) + '" target="_blank" rel="noopener noreferrer">' +
                    esc(item.example_title || item.example_url) + '</a>' +
                    (item.example_date ? ' · ' + esc(fmtDateDot(item.example_date)) : '') + '</p>'
                : '') +
            '</div>' +
            '<span class="candidate-badge">待审批</span>' +
          '</div>';
        }).join('')
      : '<p class="radar-empty">本周报道簇引用的域名都已在 config/feeds.yaml 中，暂无待审批的新源候选。</p>';

    var radar = report.radar || {};
    var activeExplorations = radar.active_explorations || [];
    var candidates = radar.candidates || [];
    var feedNames = {};
    ((state.index && state.index.feeds) || []).forEach(function (feed) { feedNames[feed.id] = feed.name; });
    var activeHTML = activeExplorations.length
      ? activeExplorations.map(function (item) {
          var names = (item.auto_feeds || []).map(function (id) { return feedNames[id] || id; }).join('、');
          return '<div class="radar-row"><span class="radar-name">' + esc(item.name) + '</span>' +
            '<span class="radar-meta">提及 ' + esc(item.count) + ' 次 · 探索源 ' + (item.auto_feeds || []).length + ' 个' +
            (names ? '（' + esc(names) + '）' : '') + ' · 到期 ' + esc(fmtDateDot(item.expires_at)) + '</span></div>';
        }).join('')
      : '<p class="radar-empty">暂无活跃的自动探索主题：新领域达到阈值后，下一轮会自动加入探索源。</p>';
    var radarCandidatesCollapsible = candidates.length > RADAR_CANDIDATE_LIMIT;
    var visibleCandidates = radarCandidatesCollapsible && !state.radarCandidatesExpanded
      ? candidates.slice(0, RADAR_CANDIDATE_LIMIT)
      : candidates;
    var candidatesHTML = candidates.length
      ? visibleCandidates.map(function (item) {
          return '<div class="radar-row"><span class="radar-name">' + esc(item.name) + '</span>' +
            '<span class="radar-meta">提及 ' + esc(item.count) + ' 次 · 最近 ' + esc(fmtDateDot(item.last_seen)) +
            (item.latest_headline ? ' · ' + esc(item.latest_headline) : '') + '</span></div>';
        }).join('') +
        (radarCandidatesCollapsible
          ? '<button type="button" class="fold-toggle" data-toggle-radar aria-expanded="' + (state.radarCandidatesExpanded ? 'true' : 'false') + '">' +
            (state.radarCandidatesExpanded
              ? '收起候选 <span class="fold-tri">▲</span>'
              : '展开其余 ' + (candidates.length - RADAR_CANDIDATE_LIMIT) + ' 个候选 <span class="fold-tri">▼</span>') +
            '</button>'
          : '')
      : '<p class="radar-empty">暂无新领域候选。</p>';

    var topEntities = report.top_entities || [];
    var entityChips = topEntities.map(function (item) {
      return '<button type="button" class="track-pill" data-entity-jump="' + esc(item.name) + '">' +
        esc(item.name) + '<span class="pill-count">' + esc(item.count) + '</span></button>';
    }).join('');

    content.innerHTML =
      '<div class="weekly-grid">' +
        '<div class="cosmic-glass weekly-panel weekly-span-7">' +
          '<div class="eyebrow">SECTION 03 · WEEKLY DIGEST · ' + esc(report.week || '') + '</div>' +
          '<h3 class="weekly-title">每周复盘与叙事证伪</h3>' +
          '<p class="weekly-summary">' + esc(report.summary || '') + '</p>' +
          (highlightHTML || '<p class="radar-empty">本周暂无亮点记录。</p>') +
        '</div>' +
        '<div class="cosmic-glass weekly-panel weekly-span-5">' +
          '<div class="eyebrow">HUMAN-IN-THE-LOOP</div>' +
          '<h3 class="sub-panel-title">高频被引新源审批</h3>' +
          '<p class="panel-copy">系统从本周报道簇引用链接中自动发现未配置域名。需人工确认后写入 <code>config/feeds.yaml</code>；系统不会自动添加。</p>' +
          '<div class="candidate-list">' + domainHTML + '</div>' +
        '</div>' +
        '<div class="cosmic-glass weekly-panel weekly-span-12">' +
          '<div class="eyebrow">EXPLORATION RADAR · SELF-ITERATING</div>' +
          '<h3 class="sub-panel-title">探索雷达（自迭代）</h3>' +
          '<p class="panel-copy">系统会记录每条信号的知识领域；不属于已跟踪领域的新领域达到阈值后，会自动在下一轮生成探索源（<code>data/radar.json</code> → <code>config/auto_feeds.yaml</code>），到期自动清理。</p>' +
          '<div class="radar-block">' +
            '<div class="radar-title">活跃探索主题（' + activeExplorations.length + '）</div>' + activeHTML +
          '</div>' +
          '<div class="radar-block">' +
            '<div class="radar-title">新领域候选（' + candidates.length + '）</div>' + candidatesHTML +
          '</div>' +
          (entityChips ? '<div class="radar-block"><div class="radar-title">本周高频实体（点击查看实体账本）</div><div class="entity-tabs">' + entityChips + '</div></div>' : '') +
        '</div>' +
      '</div>';
  }

  /* ---------- 系统健康 ---------- */

  function formatPushCell(push) {
    if (!push || typeof push !== 'object' || !Object.keys(push).length) return '—';
    return Object.keys(push).map(function (key) { return esc(key) + ': ' + esc(push[key]); }).join('<br>');
  }

  function renderHealth() {
    var content = $('health-content');
    if (!content) return;
    var health = state.health;
    if (!health) {
      content.innerHTML = '<div class="cosmic-glass glass-empty">暂无健康数据。</div>';
      return;
    }
    var alerts = health.alerts || [];
    var banner = alerts.length
      ? '<div class="health-banner alert"><span class="banner-icon">⛔</span><div><strong>抓取告警：</strong>' +
          alerts.map(function (name) { return esc(name); }).join('、') +
          ' 已连续 3 天及以上抓取失败，请检查源地址或在 config/feeds.yaml 中停用。</div></div>'
      : '<div class="health-banner"><span class="banner-icon">✓</span><div>当前没有连续 3 天及以上失败的源。' + esc(health.alert_rule || '') + '</div></div>';

    var feeds = (health.feeds || []).map(function (feed) {
      var todayText = feed.today_ok === true ? '✓ 今日正常' : (feed.today_ok === false ? '✕ 今日失败' : '· 今日无记录');
      var statusClass = feed.today_ok === true ? 'ok' : (feed.today_ok === false ? 'fail' : 'none');
      var dots = (feed.history || []).map(function (item) {
        var dotClass = item.ok === true ? 'ok' : (item.ok === false ? 'fail' : 'none');
        var label = item.ok === true ? '成功' : (item.ok === false ? '失败' : '无记录');
        return '<span class="dot ' + dotClass + '" title="' + esc(item.date + ' ' + label + (item.error ? '：' + item.error : '')) + '"></span>';
      }).join('');
      return '<article class="cosmic-glass feed-card' + (feed.alert ? ' feed-alert' : '') + '">' +
        '<div class="feed-head"><div><h4 class="feed-name">' + esc(feed.name) + '</h4><span class="feed-url">' + esc(feed.url) + '</span></div>' +
          '<span class="status-pill ' + statusClass + '">' + todayText + '</span></div>' +
        '<div class="feed-metrics">' +
          '<div><span class="metric-label">近 ' + esc(feed.sample_days) + ' 天成功率</span><span class="metric-value">' +
            (feed.success_rate == null ? '—' : esc(feed.success_rate) + '%') + '</span></div>' +
          '<div><span class="metric-label">连续失败</span><span class="metric-value' + (feed.alert ? ' metric-alert' : '') + '">' +
            esc(feed.consecutive_failures) + ' 天' + (feed.alert ? ' ⛔' : '') + '</span></div>' +
        '</div>' +
        '<div class="dots">' + dots + '</div>' +
        (feed.today_error ? '<p class="feed-error">' + esc(feed.today_error) + '</p>' : '') +
        '</article>';
    }).join('');

    var runs = health.runs || [];
    var runsHTML = runs.length
      ? '<div class="table-wrap"><table class="data-table">' +
          '<thead><tr><th>日期</th><th>源成功</th><th>抓取</th><th>窗内</th><th>事件簇</th><th>入选</th><th>写入</th><th>LLM</th><th>推送</th></tr></thead><tbody>' +
          runs.map(function (run) {
            var llm = run.llm ? esc(run.llm.provider) + '/' + esc(run.llm.model) + (run.llm.degraded ? '（降级）' : '') : '—';
            return '<tr>' +
              '<td>' + esc(run.date) + '</td>' +
              '<td>' + esc(run.feeds_ok != null ? run.feeds_ok : '—') + '/' + esc(run.feeds_total != null ? run.feeds_total : '—') + '</td>' +
              '<td>' + esc(run.items_fetched != null ? run.items_fetched : '—') + '</td>' +
              '<td>' + esc(run.items_after_window != null ? run.items_after_window : '—') + '</td>' +
              '<td>' + esc(run.clusters != null ? run.clusters : '—') + '</td>' +
              '<td>' + esc(run.items_selected != null ? run.items_selected : '—') + '</td>' +
              '<td>' + esc(run.items_written != null ? run.items_written : '—') + '</td>' +
              '<td>' + llm + '</td>' +
              '<td class="wrap">' + formatPushCell(run.push) + '</td>' +
              '</tr>';
          }).join('') +
        '</tbody></table></div>'
      : '<p class="radar-empty">暂无运行记录。</p>';

    content.innerHTML = banner +
      '<div class="feed-grid">' + feeds + '</div>' +
      '<div class="cosmic-glass runs-panel"><div class="eyebrow">RECENT RUNS · 最近运行记录</div>' + runsHTML + '</div>';
  }

  /* ---------- 阅读抽屉 ---------- */

  function findSignal(signalId, date) {
    var candidatesDates = date ? [date] : (state.index.dates || []);
    for (var i = 0; i < candidatesDates.length; i++) {
      var records = state.daily[candidatesDates[i]] || [];
      for (var j = 0; j < records.length; j++) {
        if (records[j].id === signalId) return records[j];
      }
    }
    return null;
  }

  function openDrawer(signalId, date) {
    var record = findSignal(signalId, date);
    if (!record) return;
    state.currentSignal = record;
    var track = trackOf(record);
    var meta = $('drawer-meta');
    if (meta) meta.textContent = '#' + pad2(record.rank || '') + ' / ' + track.label + ' · ' + track.code + ' · ' + fmtDateDot(record.date || date || state.date);

    var risk = record.risk || '';
    var inferred = risk.indexOf('[模型推断，未验证]') === 0;
    var riskTag = inferred ? '[模型推断，未验证]' : '见报道簇';
    var riskBody = inferred ? risk.replace(/^\[模型推断，未验证\]\s*/, '') : risk;
    var sources = (record.links || []).map(function (link) {
      var url = link.url || '';
      return '<div class="source-item">' +
        '<a class="source-link" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">' +
          '<span class="source-title">' + esc(link.title) + '</span>' +
          '<span class="source-tag' + (link.relation === '反方' ? ' oppose' : '') + '">' + esc(link.relation || '原始') +
            (link.source ? ' · ' + esc(link.source) : '') + '</span></a>' +
        '<div class="source-url-row">' +
          '<code class="source-url">' + esc(url) + '</code>' +
          '<button type="button" class="copy-btn" data-copy-url="' + esc(url) + '">复制链接</button>' +
        '</div>' +
      '</div>';
    }).join('');

    var body = $('drawer-body');
    if (!body) return;
    body.innerHTML =
      '<h2 class="drawer-title">' + esc(record.headline || record.original_title) + '</h2>' +
      '<div class="drawer-entities">' + entityTagsHTML(record) + (record.wildcard ? '<span class="wildcard-chip">🛸 奇点信号</span>' : '') + '</div>' +
      (record.trend ? '<div class="clue-box"><div class="section-label">线索追踪 · LEDGER UPDATE</div><p>' + esc(record.trend) + '</p></div>' : '') +
      (record.deep_read ? '<div class="deepread-box"><div class="section-label">站内精读 · FULL STORY（原文编译，微信内直接读）</div>' +
        String(record.deep_read).split(/\n\s*\n/).map(function (paragraph) { return '<p>' + esc(paragraph) + '</p>'; }).join('') +
        '<p class="deepread-note">由流水线在海外节点抓取原文后编译，免跳转外网；如需核对，原始报道链接见下方（外网链接需梯子环境）。</p></div>' : '') +
      '<div class="drawer-section"><div class="section-label">核心事实 · CORE FACT</div><p class="drawer-text">' + esc(record.fact) + '</p></div>' +
      (record.insight ? '<div class="drawer-section"><div class="section-label">价值与趋势解读 · STRATEGIC IMPACT</div><p class="drawer-text">' + esc(record.insight) + '</p></div>' : '') +
      (risk ? '<div class="risk-box"><div class="risk-box-head"><span class="label">反方 / 风险视角 · COUNTER-VIEW</span>' +
        '<span class="tag">' + esc(riskTag) + '</span></div><p>' + esc(riskBody) + '</p></div>' : '') +
      (record.concept ? '<div class="concept-box"><div class="section-label">大白话概念卡 · CONCEPT</div><p>' + esc(record.concept) + '</p></div>' : '') +
      (sources ? '<div class="drawer-section"><div class="section-label">相关报道簇 · SOURCE CLUSTER · 外网原文需梯子</div>' +
        '<p class="source-hint">外网原文在微信内可能打不开：可点「复制链接」，再用系统浏览器（开梯子或分应用代理）粘贴打开；站内精读已覆盖原文要点。</p>' +
        '<div class="source-list">' + sources + '</div></div>' : '') +
      '<div class="drawer-section"><div class="section-label">SOURCE · 信源</div><p class="drawer-text">' +
        esc((record.source && record.source.name) || '—') + ' · ' + esc(fmtDateDot(record.date || '')) +
        (record.source && record.source.lang ? ' · ' + esc(record.source.lang) : '') + '</p></div>';

    var drawer = $('reading-drawer');
    if (drawer) drawer.classList.remove('hidden');
    document.body.classList.add('no-scroll');
  }

  function closeDrawer() {
    var drawer = $('reading-drawer');
    if (drawer) drawer.classList.add('hidden');
    var searchOpen = $('search-modal') && !$('search-modal').classList.contains('hidden');
    if (!searchOpen) document.body.classList.remove('no-scroll');
    if ((window.location.hash || '').indexOf('#today/') === 0) {
      try { window.history.replaceState(null, '', '#daily-brief'); } catch (err) { /* ignore */ }
    }
    state.currentSignal = null;
  }

  /* ---------- 复制原文链接 & 轻提示 ---------- */

  var toastTimer = null;

  function showToast(message) {
    var toast = $('toast');
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add('show');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toast.classList.remove('show'); }, 2400);
  }

  function copyToClipboard(text, button) {
    if (!text) return;
    function done(ok) {
      if (button) {
        var original = button.getAttribute('data-label') || button.textContent;
        button.setAttribute('data-label', original);
        button.textContent = ok ? '已复制 ✓' : '复制失败';
        button.classList.toggle('copied', ok);
        setTimeout(function () {
          button.textContent = original;
          button.classList.remove('copied');
        }, 1800);
      }
      showToast(ok ? '链接已复制，可到系统浏览器粘贴打开' : '复制失败：请长按网址手动复制');
    }
    function fallback() {
      try {
        var area = document.createElement('textarea');
        area.value = text;
        area.setAttribute('readonly', '');
        area.style.position = 'fixed';
        area.style.left = '-9999px';
        area.style.top = '0';
        document.body.appendChild(area);
        area.focus();
        area.select();
        area.setSelectionRange(0, text.length);
        var ok = document.execCommand('copy');
        document.body.removeChild(area);
        done(ok);
      } catch (err) {
        done(false);
      }
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () { done(true); }).catch(fallback);
    } else {
      fallback();
    }
  }

  /* ---------- 全局搜索 ---------- */

  function openSearch() {
    var modal = $('search-modal');
    var input = $('global-search-input');
    if (!modal) return;
    modal.classList.remove('hidden');
    document.body.classList.add('no-scroll');
    ensureAllDaily().then(function () {
      if (input) input.value = '';
      renderSearchResults();
      if (input) setTimeout(function () { input.focus(); }, 40);
    }).catch(function () {
      if (input) input.value = '';
      renderSearchResults();
    });
  }

  function closeSearch() {
    var modal = $('search-modal');
    if (modal) modal.classList.add('hidden');
    var drawerOpen = $('reading-drawer') && !$('reading-drawer').classList.contains('hidden');
    if (!drawerOpen) document.body.classList.remove('no-scroll');
  }

  function renderSearchResults() {
    var input = $('global-search-input');
    var box = $('search-results');
    if (!box) return;
    var query = (input ? input.value : '').trim().toLowerCase();
    var items = allSignals().filter(function (record) {
      if (!query) return true;
      var haystack = [
        record.headline, record.fact, record.insight, record.risk, record.concept,
        (record.entities || []).join(' '), (record.fields || []).join(' '), record.original_title || ''
      ].join(' ').toLowerCase();
      return haystack.indexOf(query) !== -1;
    });
    if (!items.length) {
      box.innerHTML = '<div class="search-empty">未找到匹配「' + esc(query) + '」的情报或实体。</div>';
      return;
    }
    box.innerHTML = items.slice(0, 40).map(function (record) {
      var track = trackOf(record);
      return '<button type="button" class="search-result" data-search-result="' + esc(record.id) + '" data-search-date="' + esc(record.date) + '">' +
        '<div class="search-result-meta">' + esc(fmtDateDot(record.date)) + ' · ' + esc(track.label) + ' · ' + esc((record.entities || []).join(' / ')) + '</div>' +
        '<div class="search-result-title">' + esc(record.headline || record.original_title) + '</div>' +
        '</button>';
    }).join('');
  }

  /* ---------- 深链（推送直达：#today/YYYY-MM-DD/<signalId>） ---------- */

  function parseHash() {
    var raw = (window.location.hash || '').replace(/^#/, '');
    try { raw = decodeURIComponent(raw); } catch (err) { /* ignore */ }
    var parts = raw.split('/').filter(Boolean);
    if (parts[0] === 'today') {
      return {
        section: 'daily-brief',
        date: /^\d{4}-\d{2}-\d{2}$/.test(parts[1] || '') ? parts[1] : null,
        signalId: parts[2] || null
      };
    }
    return { section: parts[0] || null, date: null, signalId: null };
  }

  function handleDeepLink() {
    var target = parseHash();
    if (target.section !== 'daily-brief') return;
    if (!target.signalId) {
      var brief = $('daily-brief');
      if (brief) brief.scrollIntoView({ block: 'start' });
      return;
    }
    var date = target.date && state.index.dates.indexOf(target.date) !== -1 ? target.date : state.index.latest;
    loadDaily(date).then(function () {
      state.date = date;
      renderDaily();
      openDrawer(target.signalId, date);
    }).catch(function () { /* ignore */ });
  }

  /* ---------- 背景滚动渐进模糊 ---------- */

  function initBackground() {
    var img = $('bg-image');
    var fallback = $('bg-fallback');
    if (img) {
      img.addEventListener('error', function () {
        img.style.display = 'none';
        if (fallback) fallback.classList.remove('hidden');
      });
    }
    var ticking = false;
    function applyScroll() {
      var p = Math.min(Math.max(window.scrollY / (window.innerHeight * 0.85), 0), 1);
      var active = img && img.style.display !== 'none' ? img : fallback;
      if (active) {
        active.style.filter = 'blur(' + (p * 16).toFixed(2) + 'px) brightness(' + (1 - p * 0.25).toFixed(3) + ')';
        active.style.transform = 'scale(' + (1 + p * 0.06).toFixed(4) + ')';
      }
      var nav = $('top-nav');
      if (nav) nav.classList.toggle('scrolled', window.scrollY > 24);
      ticking = false;
    }
    window.addEventListener('scroll', function () {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(applyScroll);
      }
    }, { passive: true });
    applyScroll();
  }

  /* ---------- 事件绑定 ---------- */

  function bindEvents() {
    document.addEventListener('click', function (event) {
      var target = event.target;
      if (!target || !target.closest) return;
      var openSignal = target.closest('[data-open-signal]');
      if (openSignal) {
        openDrawer(openSignal.getAttribute('data-open-signal'), openSignal.getAttribute('data-date'));
        return;
      }
      var trackBtn = target.closest('[data-track]');
      if (trackBtn) {
        state.track = trackBtn.getAttribute('data-track');
        state.dailyExpanded = false;
        renderDaily();
        return;
      }
      var toggleDaily = target.closest('[data-toggle-daily]');
      if (toggleDaily) {
        state.dailyExpanded = !state.dailyExpanded;
        renderDaily();
        return;
      }
      var toggleTimeline = target.closest('[data-toggle-timeline]');
      if (toggleTimeline) {
        state.entityTimelineExpanded = !state.entityTimelineExpanded;
        renderEntityTimeline();
        return;
      }
      var toggleRadar = target.closest('[data-toggle-radar]');
      if (toggleRadar) {
        state.radarCandidatesExpanded = !state.radarCandidatesExpanded;
        var cachedReport = state.weekly[state.activeWeek];
        if (cachedReport) renderWeeklyContent(cachedReport);
        return;
      }
      var toggleEntities = target.closest('[data-toggle-entities]');
      if (toggleEntities) {
        state.entityExpanded = !state.entityExpanded;
        renderEntityTabs();
        return;
      }
      var entityTab = target.closest('[data-entity-tab]');
      if (entityTab) {
        var nextEntity = entityTab.getAttribute('data-entity-tab');
        if (nextEntity !== state.activeEntity) state.entityTimelineExpanded = false;
        state.activeEntity = nextEntity;
        renderEntityTabs();
        return;
      }
      var entityJump = target.closest('[data-entity-jump]');
      if (entityJump) {
        state.activeEntity = entityJump.getAttribute('data-entity-jump');
        state.entityQuery = '';
        state.entityTimelineExpanded = false;
        var entityInput = $('entity-search');
        if (entityInput) entityInput.value = '';
        renderEntityTabs();
        var ledger = $('entity-ledger');
        if (ledger) ledger.scrollIntoView({ behavior: 'smooth', block: 'start' });
        return;
      }
      var searchResult = target.closest('[data-search-result]');
      if (searchResult) {
        var signalId = searchResult.getAttribute('data-search-result');
        var signalDate = searchResult.getAttribute('data-search-date');
        closeSearch();
        openDrawer(signalId, signalDate);
        return;
      }
      var copyBtn = target.closest('[data-copy-url]');
      if (copyBtn) {
        event.preventDefault();
        copyToClipboard(copyBtn.getAttribute('data-copy-url') || '', copyBtn);
        return;
      }
      if (target.closest('[data-close-drawer]')) { closeDrawer(); return; }
      if (target.closest('[data-close-search]')) { closeSearch(); return; }
      if (target.closest('[data-open-search]')) { openSearch(); return; }
    });

    var dateSelect = $('date-select');
    if (dateSelect) {
      dateSelect.addEventListener('change', function () {
        state.date = dateSelect.value;
        state.dailyExpanded = false;
        loadDaily(state.date).then(function () { renderDaily(); });
      });
    }
    var entitySearch = $('entity-search');
    if (entitySearch) {
      entitySearch.addEventListener('input', function () {
        state.entityQuery = entitySearch.value.trim();
        renderEntityTabs();
      });
    }
    var weekSelect = $('week-select');
    if (weekSelect) {
      weekSelect.addEventListener('change', function () {
        state.activeWeek = weekSelect.value;
        renderWeekly();
      });
    }
    var searchInput = $('global-search-input');
    if (searchInput) searchInput.addEventListener('input', renderSearchResults);

    window.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') {
        closeSearch();
        closeDrawer();
      } else if (event.key === '/' && document.activeElement && document.activeElement.tagName !== 'INPUT' && document.activeElement.tagName !== 'TEXTAREA') {
        event.preventDefault();
        openSearch();
      }
    });

    window.addEventListener('hashchange', handleDeepLink);
  }

  /* ---------- 初始化 ---------- */

  function init() {
    bindEvents();
    initBackground();
    getJSON('data/index.json').then(function (index) {
      state.index = index;
      state.dates = index.dates || [];
      state.date = index.latest || state.dates[0] || null;
      var latest = state.date;
      var weekPromise = getJSON('data/weekly/index.json').then(function (payload) {
        state.weeklyIndex = payload;
        var weeks = (payload && payload.weeks) || [];
        state.activeWeek = weeks.length ? weeks[0].week : null;
        if (state.activeWeek) return loadWeek(state.activeWeek);
      }).catch(function () { state.weeklyIndex = { weeks: [] }; });
      var entitiesPromise = getJSON('data/entities.json').then(function (payload) {
        state.entities = payload;
      }).catch(function () { state.entities = { entities: [] }; });
      var healthPromise = getJSON('data/health.json').then(function (payload) {
        state.health = payload;
      }).catch(function () { state.health = null; });

      return Promise.all([
        latest ? loadDaily(latest) : Promise.resolve([]),
        entitiesPromise,
        weekPromise,
        healthPromise
      ]).then(function () {
        renderHero();
        renderDaily();
        renderEntityTabs();
        renderWeekly();
        renderHealth();
        handleDeepLink();
      });
    }).catch(function (err) {
      var desc = $('hero-desc');
      if (desc) desc.textContent = '数据加载失败：' + (err && err.message ? err.message : err);
      var leadSlot = $('lead-story-slot');
      if (leadSlot) {
        leadSlot.innerHTML = '<div class="fatal-error">无法加载情报数据：' + esc(err && err.message ? err.message : err) +
          '<br />请确认已运行 python -m src.main 与 python -m src.site build，并通过 HTTP 服务器访问（本地预览：python -m src.site serve）。</div>';
      }
    });
  }

  // PWA：添加到主屏幕后可全屏启动、离线翻看已读数据
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('sw.js').catch(function () { /* 注册失败不影响页面 */ });
    });
  }

  init();
})();
