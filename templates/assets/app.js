/* 前沿科技情报台 · 前端应用（纯原生 JS，无外部依赖）
 * 数据由 src/site.py 生成到 dist/data/，本文件只负责读取与渲染：
 *   data/index.json         日期与站点元数据
 *   data/daily/YYYY-MM-DD.json  每日事件信号（聚类后的记录）
 *   data/entities.json      实体账本 + 别名（实体时间线）
 *   data/weekly/index.json + data/weekly/YYYY-Www.json  每周复盘 + 新源候选
 *   data/health.json        各源抓取状态与运行记录
 */
(function () {
  'use strict';

  var app = document.getElementById('app');
  var tabsEl = document.getElementById('tabs');

  var state = {
    index: null,
    daily: {},
    entities: null,
    weeklyIndex: null,
    weekly: {},
    health: null,
    tab: 'today',
    date: null,
    week: null,
    selectedEntity: null,
    entityQuery: '',
    focusSignal: null
  };

  var TRACK_ORDER = ['A', 'B', 'C'];
  var TRACK_FALLBACK = { A: '宏观共识', B: '早期信号', C: '奇点探索' };
  var TRACK_CLASS = { A: 'track-a', B: 'track-b', C: 'track-c' };
  var REL_CLASS = { '原始': 'rel-orig', '交叉印证': 'rel-cross', '反方': 'rel-oppose', '政策': 'rel-policy' };
  var renderSeq = 0;
  var renderers = null;

  /* ---------- 基础工具 ---------- */

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }

  function trackName(code) {
    if (state.index && state.index.tracks && state.index.tracks[code] && state.index.tracks[code].name) {
      return state.index.tracks[code].name;
    }
    return TRACK_FALLBACK[code] || code || '';
  }

  function fmtDate(value) {
    return value ? String(value).slice(0, 10) : '—';
  }

  function fmtDateTime(value) {
    if (!value) return '';
    return String(value).replace('T', ' ').slice(0, 16);
  }

  function getJSON(url) {
    return fetch(url, { cache: 'no-store' }).then(function (resp) {
      if (!resp.ok) throw new Error('加载失败：' + url + '（HTTP ' + resp.status + '）');
      return resp.json();
    });
  }

  function statTile(label, value, note) {
    return '<div class="stat"><div class="stat-label">' + esc(label) + '</div>' +
      '<div class="stat-value">' + esc(value) + '</div>' +
      '<div class="stat-note">' + esc(note) + '</div></div>';
  }

  function emptyState(title, text) {
    return '<div class="empty-state"><div class="empty-icon">◌</div><h3>' + esc(title) + '</h3>' +
      '<p class="muted">' + esc(text) + '</p></div>';
  }

  function errorState(message) {
    return '<div class="empty-state"><div class="empty-icon">⚠</div><h3>页面加载失败</h3>' +
      '<p class="muted">' + esc(message) + '</p></div>';
  }

  /* ---------- 数据加载 ---------- */

  function loadDaily(date) {
    if (!state.daily[date]) {
      return getJSON('data/daily/' + encodeURIComponent(date) + '.json').then(function (payload) {
        state.daily[date] = payload.records || [];
        return state.daily[date];
      });
    }
    return Promise.resolve(state.daily[date]);
  }

  /* ---------- 标签页渲染：今日速览 ---------- */

  function cardHTML(rec) {
    var links = (rec.links || []).map(function (link) {
      var rel = link.relation || '原始';
      return '<li>' +
        '<a href="' + esc(link.url) + '" target="_blank" rel="noopener noreferrer">' + esc(link.title) + '</a>' +
        '<span class="rel ' + (REL_CLASS[rel] || '') + '">[' + esc(rel) + ']</span>' +
        (link.source ? '<span class="link-meta">' + esc(link.source) + '</span>' : '') +
        '</li>';
    }).join('');

    var entityButtons = (rec.entities || []).map(function (name) {
      return '<button type="button" class="chip" data-entity="' + esc(name) + '" title="查看实体时间线">' + esc(name) + '</button>';
    }).join('');

    var sources = (rec.sources && rec.sources.length > 1)
      ? rec.sources.map(function (s) { return esc(s.name); }).join(' · ')
      : esc((rec.source && rec.source.name) || '');

    var focused = state.focusSignal && state.focusSignal === rec.id;
    return '<article id="sig-' + esc(rec.id) + '" class="card' + (rec.wildcard ? ' card-wild' : '') + (focused ? ' is-focus' : '') + '">' +
      '<div class="card-top">' +
        '<span class="rank">#' + esc(rec.rank != null ? rec.rank : '') + '</span>' +
        '<span class="track-badge ' + (TRACK_CLASS[rec.track] || '') + '">' + esc(rec.track_name || trackName(rec.track)) + '</span>' +
        (rec.wildcard ? '<span class="wild-badge">🛸 奇点信号</span>' : '') +
        (rec.llm && rec.llm.degraded ? '<span class="degraded-badge">未解读</span>' : '') +
        '<span class="card-source">' + sources + '</span>' +
      '</div>' +
      '<h4 class="card-title">' + esc(rec.headline || rec.original_title) + '</h4>' +
      '<p class="card-fact">' + esc(rec.fact) + '</p>' +
      (rec.insight ? '<div class="block block-insight"><div class="block-label">价值与趋势</div><p>' + esc(rec.insight) + '</p></div>' : '') +
      (rec.risk ? '<div class="block block-risk"><div class="block-label">反方 / 风险视角</div><p>' + esc(rec.risk) + '</p></div>' : '') +
      (rec.trend ? '<div class="block block-trend"><p>' + esc(rec.trend) + '</p></div>' : '') +
      (rec.concept ? '<div class="concept-card"><span class="concept-label">💡 概念卡</span><p>' + esc(rec.concept) + '</p></div>' : '') +
      (entityButtons ? '<div class="entity-row"><span class="entity-row-label">实体</span>' + entityButtons + '</div>' : '') +
      (links ? '<div class="links"><div class="block-label">相关报道</div><ul class="link-list">' + links + '</ul></div>' : '') +
      '</article>';
  }

  function renderToday() {
    if (!state.index) return Promise.resolve(errorState('站点索引未加载'));

    return Promise.resolve().then(function () {
      var dates = state.index.dates || [];
      if (!dates.length) {
        return emptyState('暂无日报数据', '先运行 python -m src.main 生成一期日报，再运行 python -m src.site build。');
      }
      var date = state.date && dates.indexOf(state.date) !== -1 ? state.date : state.index.latest;
      state.date = date;
      return loadDaily(date);
    }).then(function (records) {
      if (typeof records === 'string') return records; // emptyState 的 HTML
      if (!Array.isArray(records)) return records;

      var dates = state.index.dates || [];
      var date = state.date;
      var sorted = records.slice().sort(function (a, b) { return (a.rank || 99) - (b.rank || 99); });

      var counts = { A: 0, B: 0, C: 0 };
      var sourceSet = {};
      var wildcard = null;
      var degraded = false;
      var multiSourceCount = 0;

      sorted.forEach(function (rec) {
        counts[rec.track] = (counts[rec.track] || 0) + 1;
        var sources = rec.sources && rec.sources.length ? rec.sources : (rec.source ? [rec.source] : []);
        sources.forEach(function (source) { if (source && source.name) sourceSet[source.name] = true; });
        if ((rec.links || []).length > 1) multiSourceCount += 1;
        if (rec.wildcard) wildcard = rec;
        if (rec.llm && rec.llm.degraded) degraded = true;
      });

      var options = dates.map(function (d) {
        return '<option value="' + esc(d) + '"' + (d === date ? ' selected' : '') + '>' + esc(d) + '</option>';
      }).join('');

      var html = '<section class="page-head">' +
        '<div>' +
          '<h2 class="page-title">今日速览 <span class="page-date">' + esc(date) + '</span></h2>' +
          '<p class="page-desc">按「宏观共识 / 早期信号 / 奇点探索」三轨展示当日核心信号；每条信号是一个事件簇，附全部相关报道链接。</p>' +
        '</div>' +
        '<label class="field">查看日期 <select id="date-select">' + options + '</select></label>' +
        '</section>';

      html += '<section class="stat-row">' +
        statTile('今日信号', sorted.length, '事件聚类后的核心信号') +
        statTile('宏观共识', counts.A || 0, 'A 轨') +
        statTile('早期信号', counts.B || 0, 'B 轨') +
        statTile('奇点探索', counts.C || 0, 'C 轨') +
        statTile('引用来源', Object.keys(sourceSet).length, '不同来源数') +
        '</section>';

      if (degraded) {
        html += '<div class="banner banner-warn"><span class="banner-icon">⚠</span><div><strong>本期内容已降级：</strong>LLM 不可用，部分信号只提供标题与原文摘要，未经解读。</div></div>';
      }
      if (wildcard) {
        html += '<div class="banner banner-wild"><span class="banner-icon">🛸</span><div><strong>今日最不可思议的奇点信号：</strong>' + esc(wildcard.headline) + '</div></div>';
      }
      if (!sorted.length) {
        html += emptyState('当日没有信号', '这一天没有通过 24 小时时间窗过滤的条目。');
      }

      TRACK_ORDER.forEach(function (track) {
        var list = sorted.filter(function (rec) { return rec.track === track; });
        html += '<section class="track-section">' +
          '<div class="track-head">' +
            '<h3><span class="track-badge ' + TRACK_CLASS[track] + '">' + esc(trackName(track)) + '</span>' +
              '<span class="track-code">轨道 ' + esc(track) + '</span></h3>' +
            '<span class="muted">' + list.length + ' 条</span>' +
          '</div>' +
          (list.length ? '<div class="card-grid">' + list.map(cardHTML).join('') + '</div>' : '<p class="empty-inline">本轨今日暂无信号。</p>') +
          '</section>';
      });

      if (multiSourceCount) {
        html += '<p class="footnote">有 ' + multiSourceCount + ' 条信号包含 2 篇及以上相关报道（已按事件聚类合并，见链接上的 [原始] / [交叉印证] / [政策] / [反方] 标签）。</p>';
      }
      return html;
    });
  }

  /* ---------- 标签页渲染：实体时间线 ---------- */

  function renderEntities() {
    if (!state.entities) {
      return getJSON('data/entities.json').then(function (payload) {
        state.entities = payload;
        return renderEntities();
      });
    }
    var list = state.entities.entities || [];
    if (!list.length) {
      return Promise.resolve(emptyState('实体账本为空', '运行一次日报流水线后，系统会从信号中抽取出规范实体并记入 data/entities.json。'));
    }
    if (!state.selectedEntity || !list.some(function (e) { return e.name === state.selectedEntity; })) {
      state.selectedEntity = list[0].name;
    }

    return Promise.resolve(
      '<section class="page-head">' +
        '<div>' +
          '<h2 class="page-title">实体时间线</h2>' +
          '<p class="page-desc">基于 data/entities.json 即时检索；点击任意公司 / 技术 / 政策标签，查看它跨天的演变脉络。</p>' +
        '</div>' +
      '</section>' +
      '<section class="entity-layout">' +
        '<aside class="entity-panel">' +
          '<label class="field field-grow">搜索实体 <input id="entity-search" type="search" placeholder="公司 / 技术 / 政策，如 OpenAI、具身智能" value="' + esc(state.entityQuery) + '" autocomplete="off" /></label>' +
          '<div id="entity-list" class="entity-list"></div>' +
        '</aside>' +
        '<div id="entity-detail" class="entity-detail"></div>' +
      '</section>'
    );
  }

  function entityMatches(entity, query) {
    if (!query) return true;
    var q = query.toLowerCase();
    if (String(entity.name).toLowerCase().indexOf(q) !== -1) return true;
    return (entity.aliases || []).some(function (alias) {
      return String(alias).toLowerCase().indexOf(q) !== -1;
    });
  }

  function renderEntityList() {
    var container = document.getElementById('entity-list');
    if (!container || !state.entities) return;

    var all = state.entities.entities || [];
    var filtered = all.filter(function (entity) { return entityMatches(entity, state.entityQuery); });

    if (!filtered.length) {
      container.innerHTML = '<p class="empty-inline">没有匹配「' + esc(state.entityQuery) + '」的实体。</p>';
    } else {
      container.innerHTML = filtered.map(function (entity) {
        var selected = entity.name === state.selectedEntity;
        return '<button type="button" class="entity-item' + (selected ? ' is-selected' : '') + '" data-entity="' + esc(entity.name) + '" aria-pressed="' + (selected ? 'true' : 'false') + '">' +
          '<span class="entity-item-name">' + esc(entity.name) + '</span>' +
          '<span class="entity-item-meta">' + esc(entity.mention_count) + ' 次 · 最近 ' + esc(fmtDate(entity.last_seen)) + '</span>' +
          '</button>';
      }).join('');
    }
    renderEntityDetail();
  }

  function renderEntityDetail() {
    var container = document.getElementById('entity-detail');
    if (!container || !state.entities) return;

    var entity = (state.entities.entities || []).filter(function (item) {
      return item.name === state.selectedEntity;
    })[0];

    if (!entity) {
      container.innerHTML = '<div class="empty-state"><h3>选择一个实体</h3><p class="muted">在左侧列表点击任意实体，即可查看它的跨天时间线。</p></div>';
      return;
    }

    var aliases = (entity.aliases || []).filter(Boolean);
    var history = (entity.history || []).slice().sort(function (a, b) {
      return String(b.date).localeCompare(String(a.date));
    });

    var timeline = history.map(function (entry) {
      return '<li class="timeline-item">' +
        '<div class="timeline-meta">' +
          '<span class="timeline-date">' + esc(fmtDate(entry.date)) + '</span>' +
          '<span class="track-badge ' + (TRACK_CLASS[entry.track] || '') + '">' + esc(trackName(entry.track)) + '</span>' +
        '</div>' +
        (entry.url
          ? '<a class="timeline-headline" href="' + esc(entry.url) + '" target="_blank" rel="noopener noreferrer">' + esc(entry.headline) + '</a>'
          : '<span class="timeline-headline">' + esc(entry.headline) + '</span>') +
        (entry.fact ? '<p class="timeline-fact">' + esc(entry.fact) + '</p>' : '') +
        '</li>';
    }).join('');

    container.innerHTML = '<div class="entity-detail-head">' +
        '<div>' +
          '<h3 class="entity-detail-name">' + esc(entity.name) + '</h3>' +
          '<p class="entity-detail-meta">提及 ' + esc(entity.mention_count) + ' 次 · 首次 ' + esc(fmtDate(entity.first_seen)) + ' · 最近 ' + esc(fmtDate(entity.last_seen)) + '</p>' +
        '</div>' +
        '<span class="entity-detail-badge">' + history.length + ' 条信号</span>' +
      '</div>' +
      (aliases.length ? '<p class="entity-aliases">别名：' + aliases.map(function (a) { return '<span class="alias-tag">' + esc(a) + '</span>'; }).join('') + '</p>' : '') +
      (timeline ? '<ol class="timeline">' + timeline + '</ol>' : '<p class="empty-inline">暂无时间线记录。</p>');
  }

  function selectEntity(name) {
    state.selectedEntity = name;
    if (state.tab === 'entities') {
      renderEntityList();
    } else {
      state.entityQuery = '';
      showTab('entities');
    }
  }

  /* ---------- 标签页渲染：每周复盘 ---------- */

  function renderWeekly() {
    var ensureIndex = state.weeklyIndex
      ? Promise.resolve(state.weeklyIndex)
      : getJSON('data/weekly/index.json').then(function (payload) { state.weeklyIndex = payload; return payload; });

    return ensureIndex.then(function (index) {
      var weeks = (index && index.weeks) || [];
      if (!weeks.length) {
        return emptyState('暂无周报', '有日报数据后，系统会按 ISO 周自动生成复盘与新源候选。');
      }
      var weekKey = state.week && weeks.some(function (w) { return w.week === state.week; }) ? state.week : weeks[0].week;
      state.week = weekKey;
      if (state.weekly[weekKey]) return state.weekly[weekKey];
      return getJSON('data/weekly/' + encodeURIComponent(weekKey) + '.json').then(function (report) {
        state.weekly[weekKey] = report;
        return report;
      });
    }).then(function (maybeReport) {
      if (typeof maybeReport === 'string') return maybeReport;
      return (function () {
        var report = maybeReport;
        var weeks = (state.weeklyIndex && state.weeklyIndex.weeks) || [];
        var weekKey = report.week || state.week;

        var options = weeks.map(function (w) {
          return '<option value="' + esc(w.week) + '"' + (w.week === weekKey ? ' selected' : '') + '>' +
            esc(w.week) + '（' + esc(w.week_start) + ' ~ ' + esc(w.week_end) + '）</option>';
        }).join('');

        var trackCounts = report.track_counts || {};
        var total = report.signal_count || 0;
        var bars = TRACK_ORDER.map(function (track) {
          var value = trackCounts[track] || 0;
          var pct = total ? Math.round((value / total) * 100) : 0;
          return '<div class="bar-row">' +
            '<span class="track-badge ' + TRACK_CLASS[track] + '">' + esc(trackName(track)) + '</span>' +
            '<div class="bar-track" role="img" aria-label="' + esc(trackName(track)) + ' ' + value + ' 条，占 ' + pct + '%">' +
              '<div class="bar-fill ' + TRACK_CLASS[track] + '" style="width:' + pct + '%"></div>' +
            '</div>' +
            '<span class="bar-value">' + value + ' 条 <span class="muted">' + pct + '%</span></span>' +
            '</div>';
        }).join('');

        var highlights = (report.highlights || []).map(function (rec) {
          return '<li class="highlight-item">' +
            '<div class="highlight-meta">' +
              '<span class="timeline-date">' + esc(fmtDate(rec.date)) + '</span>' +
              '<span class="track-badge ' + (TRACK_CLASS[rec.track] || '') + '">' + esc(rec.track_name || trackName(rec.track)) + '</span>' +
              (rec.wildcard ? '<span class="wild-badge">🛸 奇点信号</span>' : '') +
            '</div>' +
            (rec.url
              ? '<a class="timeline-headline" href="' + esc(rec.url) + '" target="_blank" rel="noopener noreferrer">' + esc(rec.headline) + '</a>'
              : '<span class="timeline-headline">' + esc(rec.headline) + '</span>') +
            '<p class="timeline-fact">' + esc(rec.fact) + '</p>' +
            '</li>';
        }).join('');

        var entityChips = (report.top_entities || []).map(function (item) {
          return '<button type="button" class="chip" data-entity="' + esc(item.name) + '">' +
            esc(item.name) + ' <span class="chip-count">' + esc(item.count) + '</span></button>';
        }).join('');

        var domains = report.new_domain_candidates || [];
        var domainBlock = domains.length
          ? '<div class="table-wrap"><table class="table">' +
              '<thead><tr><th>候选域名</th><th>本周被引</th><th>示例链接</th></tr></thead>' +
              '<tbody>' + domains.map(function (item) {
                return '<tr>' +
                  '<td><code>' + esc(item.domain) + '</code></td>' +
                  '<td>' + esc(item.count) + ' 次</td>' +
                  '<td><a href="' + esc(item.example_url) + '" target="_blank" rel="noopener noreferrer">' + esc(item.example_title || item.example_url) + '</a>' +
                    '<span class="muted"> · ' + esc(fmtDate(item.example_date)) + '</span></td>' +
                  '</tr>';
              }).join('') + '</tbody></table></div>' +
            '<p class="footnote">' + esc(report.new_domain_note || '') + '</p>'
          : '<div class="empty-state compact">' +
              '<h3>本周暂无待审批的新源候选</h3>' +
              '<p class="muted">本周报道簇引用的域名都已配置在 <code>config/feeds.yaml</code> 中。当后续出现未配置域名的链接时，这里会自动列出 Top 5 待你人工确认。</p>' +
            '</div>';

        // 探索雷达：自迭代的新领域检测与自动探索源
        var radarData = report.radar || {};
        var radarActive = radarData.active_explorations || [];
        var radarCandidates = radarData.candidates || [];
        var feedNameById = {};
        ((state.index && state.index.feeds) || []).forEach(function (feed) { feedNameById[feed.id] = feed.name; });
        var radarActiveHtml = radarActive.length
          ? radarActive.map(function (item) {
              var feedNames = (item.auto_feeds || []).map(function (id) { return feedNameById[id] || id; }).join('、');
              return '<div class="radar-item"><strong>' + esc(item.name) + '</strong>' +
                '<span class="muted"> 提及 ' + esc(item.count) + ' 次 · 探索源：' + esc(feedNames || '—') +
                ' · 到期 ' + esc(fmtDate(item.expires_at)) + '</span></div>';
            }).join('')
          : '<p class="empty-inline">暂无活跃的自动探索主题（新领域达到阈值后，下一轮会自动加入探索源）。</p>';
        var radarCandidatesHtml = radarCandidates.length
          ? radarCandidates.map(function (item) {
              return '<div class="radar-item"><strong>' + esc(item.name) + '</strong>' +
                '<span class="muted"> 提及 ' + esc(item.count) + ' 次 · 最近 ' + esc(fmtDate(item.last_seen)) + '</span>' +
                (item.latest_headline ? ' <span class="muted">· ' + esc(item.latest_headline) + '</span>' : '') + '</div>';
            }).join('')
          : '<p class="empty-inline">暂无新领域候选。</p>';
        var radarPanel = '<section class="panel">' +
            '<h3 class="panel-title">探索雷达（自迭代）</h3>' +
            '<p class="footnote" style="margin-top:0">系统记录每条信号的知识领域；不属于已跟踪领域的新领域达到阈值后，会自动在下一轮生成探索源（<code>data/radar.json</code> → <code>config/auto_feeds.yaml</code>），到期自动清理。</p>' +
            '<div class="radar-block"><div class="block-label">活跃探索主题（' + radarActive.length + '）</div>' + radarActiveHtml + '</div>' +
            '<div class="radar-block"><div class="block-label">新领域候选（' + radarCandidates.length + '）</div>' + radarCandidatesHtml + '</div>' +
          '</section>';

        return '<section class="page-head">' +
            '<div>' +
              '<h2 class="page-title">每周复盘 <span class="page-date">' + esc(weekKey) + '</span></h2>' +
              '<p class="page-desc">' + esc(report.summary || '') + '</p>' +
            '</div>' +
            '<label class="field">选择周 <select id="week-select">' + options + '</select></label>' +
          '</section>' +
          '<section class="stat-row">' +
            statTile('本周信号', total, ((report.days_covered || []).length) + ' 天有数据') +
            statTile('奇点信号', report.wildcard_count || 0, '最不可思议 / 最具奇点感') +
            statTile('高频实体', (report.top_entities || []).length, '按本周提及次数') +
            statTile('新源候选', domains.length, '待人工审批') +
          '</section>' +
          '<div class="two-col">' +
            '<section class="panel">' +
              '<h3 class="panel-title">三轨信号分布</h3>' +
              '<div class="bars">' + bars + '</div>' +
            '</section>' +
            '<section class="panel">' +
              '<h3 class="panel-title">本周高频实体</h3>' +
              '<div class="chips">' + (entityChips || '<span class="muted">本周信号未抽出实体。</span>') + '</div>' +
              '<p class="footnote">点击实体跳转「实体时间线」查看跨天演变。</p>' +
            '</section>' +
          '</div>' +
          '<section class="panel">' +
            '<h3 class="panel-title">本周亮点信号</h3>' +
            (highlights ? '<ol class="highlight-list">' + highlights + '</ol>' : '<p class="empty-inline">本周暂无亮点记录。</p>') +
          '</section>' +
          '<section class="panel">' +
            '<h3 class="panel-title">新源候选（Human-in-the-loop）</h3>' +
            '<p class="footnote" style="margin-top:0">仅列出待人工审批的候选域名，系统不会自动添加数据源。</p>' +
            domainBlock +
          '</section>' +
          radarPanel;
      })();
    });
  }

  /* ---------- 标签页渲染：系统健康 ---------- */

  function formatPushCell(push) {
    if (!push || typeof push !== 'object' || !Object.keys(push).length) return '—';
    return Object.keys(push).map(function (key) {
      return '<div>' + esc(key) + ': ' + esc(push[key]) + '</div>';
    }).join('');
  }

  function renderHealth() {
    var ensure = state.health
      ? Promise.resolve(state.health)
      : getJSON('data/health.json').then(function (payload) { state.health = payload; return payload; });

    return ensure.then(function (health) {
      var feeds = health.feeds || [];
      var runs = health.runs || [];
      var alerts = health.alerts || [];

      var html = '<section class="page-head">' +
        '<div>' +
          '<h2 class="page-title">系统健康状态</h2>' +
          '<p class="page-desc">各 RSS 源抓取成功率与最近运行记录。' + esc(health.alert_rule || '') + '。</p>' +
        '</div>' +
        '</section>';

      if (alerts.length) {
        html += '<div class="banner banner-alert"><span class="banner-icon">⛔</span><div><strong>抓取告警：</strong>' +
          alerts.map(function (name) { return esc(name); }).join('、') +
          ' 已连续 3 天及以上抓取失败，请检查源地址或在 config/feeds.yaml 中停用。</div></div>';
      } else {
        html += '<div class="banner banner-ok"><span class="banner-icon">✓</span><div>当前没有连续 3 天及以上失败的源。</div></div>';
      }

      var sampleDays = feeds.length ? feeds[0].sample_days : 0;
      html += '<section class="panel"><h3 class="panel-title">数据源状态（近 ' + esc(sampleDays) + ' 天有记录）</h3><div class="feed-grid">';

      feeds.forEach(function (feed) {
        var todayText = feed.today_ok === true ? '✓ 今日正常' : (feed.today_ok === false ? '✕ 今日失败' : '· 今日无记录');
        var statusClass = feed.today_ok === true ? 'status-ok' : (feed.today_ok === false ? 'status-fail' : 'status-none');
        var dots = (feed.history || []).map(function (h) {
          var okCls = h.ok === true ? 'dot-ok' : (h.ok === false ? 'dot-fail' : 'dot-none');
          var label = h.ok === true ? '成功' : (h.ok === false ? '失败' : '无记录');
          var titleText = h.date + ' ' + label + (h.error ? '：' + h.error : '');
          return '<span class="dot ' + okCls + '" title="' + esc(titleText) + '" aria-label="' + esc(titleText) + '"></span>';
        }).join('');

        html += '<article class="feed-card' + (feed.alert ? ' feed-alert' : '') + '">' +
          '<div class="feed-head">' +
            '<div><h4 class="feed-name">' + esc(feed.name) + '</h4><span class="muted small">' + esc(feed.url) + '</span></div>' +
            '<span class="status-pill ' + statusClass + '">' + todayText + '</span>' +
          '</div>' +
          '<div class="feed-metrics">' +
            '<div><span class="metric-label">近 ' + esc(feed.sample_days) + ' 天成功率</span>' +
              '<span class="metric-value">' + (feed.success_rate == null ? '—' : esc(feed.success_rate) + '%') + '</span></div>' +
            '<div><span class="metric-label">连续失败</span>' +
              '<span class="metric-value' + (feed.alert ? ' metric-alert' : '') + '">' + esc(feed.consecutive_failures) + ' 天' + (feed.alert ? ' ⛔' : '') + '</span></div>' +
          '</div>' +
          '<div class="dots">' + (dots || '<span class="muted small">暂无抓取记录</span>') + '</div>' +
          (feed.today_error ? '<p class="feed-error">' + esc(feed.today_error) + '</p>' : '') +
          '</article>';
      });

      html += '</div></section>';

      html += '<section class="panel"><h3 class="panel-title">最近运行记录</h3>';
      if (!runs.length) {
        html += '<p class="empty-inline">暂无运行记录。</p>';
      } else {
        html += '<div class="table-wrap"><table class="table">' +
          '<thead><tr><th>日期</th><th>源成功</th><th>抓取条目</th><th>窗内</th><th>事件簇</th><th>入选</th><th>写入</th><th>LLM</th><th>推送</th></tr></thead><tbody>' +
          runs.map(function (run) {
            var llm = run.llm
              ? esc(run.llm.provider) + '/' + esc(run.llm.model) + (run.llm.degraded ? ' <span class="degraded-badge">降级</span>' : '')
              : '—';
            return '<tr>' +
              '<td>' + esc(run.date) + '</td>' +
              '<td>' + esc(run.feeds_ok != null ? run.feeds_ok : '—') + '/' + esc(run.feeds_total != null ? run.feeds_total : '—') + '</td>' +
              '<td>' + esc(run.items_fetched != null ? run.items_fetched : '—') + '</td>' +
              '<td>' + esc(run.items_after_window != null ? run.items_after_window : '—') + '</td>' +
              '<td>' + esc(run.clusters != null ? run.clusters : '—') + '</td>' +
              '<td>' + esc(run.items_selected != null ? run.items_selected : '—') + '</td>' +
              '<td>' + esc(run.items_written != null ? run.items_written : '—') + '</td>' +
              '<td>' + llm + '</td>' +
              '<td class="push-cell">' + formatPushCell(run.push) + '</td>' +
              '</tr>';
          }).join('') +
          '</tbody></table></div>';
      }
      html += '</section>';
      return html;
    });
  }

  /* ---------- 标签页切换 ---------- */

  function parseHash() {
    var raw = (window.location.hash || '').replace(/^#/, '');
    var parts = raw.split('/').filter(Boolean).map(function (part) {
      try {
        return decodeURIComponent(part);
      } catch (err) {
        return part;
      }
    });
    var tab = parts[0] && renderers && renderers[parts[0]] ? parts[0] : 'today';
    var datePart = parts[1] && /^\d{4}-\d{2}-\d{2}$/.test(parts[1]) ? parts[1] : null;
    var signalPart = parts[2] ? parts[2] : null;
    return { tab: tab, date: datePart, signal: signalPart };
  }

  function currentTabFromHash() {
    return parseHash().tab;
  }

  function bindTab(tab) {
    if (tab === 'today') {
      var dateSelect = document.getElementById('date-select');
      if (dateSelect) {
        dateSelect.addEventListener('change', function (event) {
          state.focusSignal = null;
          showTab('today', { date: event.target.value });
        });
      }
      if (state.focusSignal) {
        var focusEl = document.getElementById('sig-' + state.focusSignal);
        if (focusEl) {
          window.requestAnimationFrame(function () {
            focusEl.scrollIntoView({ block: 'start' });
          });
        }
      }
    } else if (tab === 'entities') {
      var input = document.getElementById('entity-search');
      if (input) {
        input.addEventListener('input', function () {
          state.entityQuery = input.value.trim();
          renderEntityList();
        });
      }
      renderEntityList();
    } else if (tab === 'weekly') {
      var weekSelect = document.getElementById('week-select');
      if (weekSelect) {
        weekSelect.addEventListener('change', function (event) {
          showTab('weekly', { week: event.target.value });
        });
      }
    }
  }

  function showTab(tab, opts) {
    if (!renderers[tab]) tab = 'today';
    state.tab = tab;
    if (opts && opts.date) state.date = opts.date;
    if (opts && opts.week) state.week = opts.week;

    Array.prototype.forEach.call(tabsEl.querySelectorAll('.tab'), function (btn) {
      var active = btn.getAttribute('data-tab') === tab;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });

    var seq = ++renderSeq;
    app.innerHTML = '<div class="loading">正在加载…</div>';
    Promise.resolve()
      .then(function () { return renderers[tab](); })
      .then(function (html) {
        if (seq !== renderSeq) return;
        app.innerHTML = html;
        bindTab(tab);
      })
      .catch(function (err) {
        if (seq !== renderSeq) return;
        app.innerHTML = errorState(err && err.message ? err.message : String(err));
      });
  }

  /* ---------- 事件绑定与初始化 ---------- */

  app.addEventListener('click', function (event) {
    var target = event.target && event.target.closest ? event.target.closest('[data-entity]') : null;
    if (!target) return;
    var name = target.getAttribute('data-entity');
    if (name) selectEntity(name);
  });

  tabsEl.addEventListener('click', function (event) {
    var btn = event.target && event.target.closest ? event.target.closest('.tab') : null;
    if (!btn) return;
    var tab = btn.getAttribute('data-tab');
    if (window.location.hash === '#' + tab) {
      if (state.tab !== tab) showTab(tab);
    } else {
      window.location.hash = tab;
    }
  });

  window.addEventListener('hashchange', function () {
    var target = parseHash();
    state.focusSignal = target.signal;
    if (state.tab !== target.tab || target.signal || target.date) {
      showTab(target.tab, { date: target.date || undefined });
    }
  });

  renderers = { today: renderToday, entities: renderEntities, weekly: renderWeekly, health: renderHealth };

  function init() {
    getJSON('data/index.json').then(function (index) {
      state.index = index;
      var titleEl = document.getElementById('site-title');
      if (titleEl && index.site_title) titleEl.textContent = index.site_title;
      var timeEl = document.getElementById('build-time');
      if (timeEl) timeEl.textContent = '更新于 ' + fmtDateTime(index.generated_at);
      var target = parseHash();
      state.focusSignal = target.signal;
      return showTab(target.tab, { date: target.date || undefined });
    }).catch(function (err) {
      app.innerHTML = errorState(err && err.message ? err.message : String(err));
    });
  }

  // PWA：支持「添加到主屏幕」后离线/全屏启动（仅 https 或 localhost 生效，本地预览 127.0.0.1 也可）
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('sw.js').catch(function () { /* 注册失败不影响页面使用 */ });
    });
  }

  init();
})();
