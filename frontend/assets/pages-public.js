// 公开页面：报告列表、P1 视频研判页、P2 机型对比、P3 避坑指南。
// 页面形态 = 研判报告文档：文字/列表/表格/徽章/时间线；全站图表数量 0。

import { api } from './api.js';
import { route } from './router.js';
import {
  RiskBadge,
  LoadingBox,
  EmptyBox,
  ErrorBox,
  MarkText,
  StatusTag,
  SEED_TYPE_NAMES,
  painName,
  formatPercent,
  formatDate,
  arrowClass,
  directionArrow,
  severityClass,
  riskClass,
  showToast,
} from './ui.js';

const SEED_FILTERS = [
  { value: '', label: '全部' },
  { value: 'review', label: '评测横评' },
  { value: 'unboxing', label: '开箱上手' },
  { value: 'followup', label: '追评/长期' },
];

export const ReportListPage = {
  components: { RiskBadge, LoadingBox, EmptyBox, ErrorBox, StatusTag },
  data() {
    return { loading: true, error: '', items: [], filter: '', filters: SEED_FILTERS };
  },
  computed: {
    countText() {
      return `共 ${this.items.length} 份已收录视频研判`;
    },
  },
  mounted() {
    document.title = '研判报告 · 石头扫地机器人评论区避坑研判';
    this.load();
  },
  methods: {
    async load() {
      this.loading = true;
      this.error = '';
      try {
        const data = await api.get('/api/v1/videos', { seed_type: this.filter || null });
        this.items = data.items || [];
      } catch (err) {
        this.error = err.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    pickFilter(value) {
      if (this.filter === value) return;
      this.filter = value;
      this.load();
    },
    seedLabel(type) {
      return SEED_TYPE_NAMES[type] || type || '';
    },
  },
  template: `
    <section class="page">
      <header class="page-header report-index-header">
        <p class="eyebrow">评论区售后痛点与避坑研判</p>
        <h1>石头扫地机器人 · 研判报告</h1>
        <p class="lede">基于种子 BV 白名单视频的评论区、楼中楼与弹幕，按统一口径生成风险等级、硬件缺陷清单与可追溯的原评论证据链。这里是报告入口，不是数据大屏。</p>
        <p class="small-note">数据仅用于本项目研究；不展示播放量/互动数字，不包含明文 UID、昵称或城市。</p>
      </header>

      <div class="filter-bar" role="group" aria-label="按视频类型筛选">
        <button
          v-for="f in filters"
          :key="f.value"
          type="button"
          :class="['chip-btn', filter === f.value ? 'active' : '']"
          :aria-pressed="filter === f.value ? 'true' : 'false'"
          @click="pickFilter(f.value)"
        >{{ f.label }}</button>
        <span class="filter-count">{{ countText }}</span>
      </div>

      <LoadingBox v-if="loading" text="正在加载报告列表…" />
      <ErrorBox v-else-if="error" :message="error" retry-label="重新加载" @retry="load" />
      <EmptyBox v-else-if="!items.length" title="暂无符合条件的视频" text="请等待成员 A 采集完成，或切换其他视频类型。" />
      <div v-else class="report-list">
        <a v-for="item in items" :key="item.bv" :href="'/report/' + item.bv" class="report-row">
          <div class="report-row-main">
            <div class="report-row-title">{{ item.title || item.bv }}</div>
            <div class="meta-row">
              <span class="mono">{{ item.bv }}</span>
              <span class="tag">{{ seedLabel(item.seed_type) }}</span>
              <span v-if="item.published_batch" class="muted">已发布批次 {{ item.published_batch }}</span>
              <span v-else class="muted">暂无已发布研判</span>
              <StatusTag v-if="item.pending_review" tone="warn">有新批次待复核</StatusTag>
            </div>
          </div>
          <div class="report-row-risk">
            <RiskBadge
              v-if="item.published"
              :score="item.risk_score"
              :level="item.risk_level"
              :level-key="item.risk_level_key"
              size="sm"
            />
            <span v-else class="unpublished-note">待发布</span>
            <span v-if="item.credibility !== null && item.credibility !== undefined" class="credibility-inline">可信度 {{ Number(item.credibility).toFixed(3) }}</span>
          </div>
        </a>
      </div>
      <footer class="page-footnote">AI 研判，仅供参考，经人工复核后发布。</footer>
    </section>
  `,
};

export const ReportPage = {
  components: { RiskBadge, LoadingBox, EmptyBox, ErrorBox, MarkText, StatusTag },
  data() {
    return {
      bv: (route.path.match(/^\/report\/([^/]+)\/?$/) || [])[1] || '',
      report: null,
      loading: true,
      error: '',
      evidence: {},
    };
  },
  computed: {
    trendEntries() {
      if (!this.report || !this.report.trend) return [];
      return Object.entries(this.report.trend)
        .map(([code, value]) => ({ code, name: painName(code), ...value }))
        .sort((a, b) => (Number(b.curr) || 0) - (Number(a.curr) || 0) || (Number(b.prev) || 0) - (Number(a.prev) || 0));
    },
    validSummary() {
      if (!this.report) return '';
      return `有效样本 ${this.report.valid_n} / 抓取 ${this.report.total_n} 条讨论（水军/软广按 0.2 统计权重计）`;
    },
  },
  mounted() {
    this.load();
  },
  methods: {
    painName,
    formatPercent,
    formatDate,
    arrowClass,
    directionArrow,
    severityClass,
    riskClass,
    async load() {
      this.loading = true;
      this.error = '';
      this.evidence = {};
      if (!this.bv) {
        this.error = '缺少 BV 编号';
        this.loading = false;
        return;
      }
      try {
        const batch = route.query.batch || 'latest';
        this.report = await api.get(`/api/v1/report/${encodeURIComponent(this.bv)}`, { batch });
        document.title = `${this.report.title || this.bv} · 避坑研判`;
      } catch (err) {
        this.error = err.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    stateFor(code) {
      if (!this.evidence[code]) {
        this.evidence[code] = { open: false, loading: false, loaded: false, error: '', items: [], next: null, total: 0 };
      }
      return this.evidence[code];
    },
    async toggleEvidence(code) {
      const state = this.stateFor(code);
      if (state.open) {
        state.open = false;
        return;
      }
      state.open = true;
      if (!state.loaded) await this.fetchEvidence(code, false);
    },
    async fetchEvidence(code, more) {
      const state = this.stateFor(code);
      if (!this.report) return;
      state.loading = true;
      state.error = '';
      try {
        const data = await api.get('/api/v1/evidence', {
          pain_code: code,
          bv: this.report.bv,
          batch: this.report.batch,
          cursor: more ? state.next : null,
          limit: 5,
        });
        state.items = more ? state.items.concat(data.list || []) : data.list || [];
        state.next = data.next_cursor;
        state.total = data.total;
        state.loaded = true;
      } catch (err) {
        state.error = err.message || String(err);
      } finally {
        state.loading = false;
      }
    },
    loadMore(code) {
      return this.fetchEvidence(code, true);
    },
  },
  template: `
    <section class="page report-page">
      <div class="breadcrumb"><a href="/">← 返回报告列表</a></div>

      <LoadingBox v-if="loading" text="正在加载研判报告…" />
      <ErrorBox v-else-if="error" :message="error" retry-label="重新加载" @retry="load" />
      <template v-else-if="report">
        <header class="report-header">
          <div class="report-title-row">
            <h1>
              <a :href="'https://www.bilibili.com/video/' + report.bv" target="_blank" rel="noopener noreferrer" class="title-link">
                {{ report.title || report.bv }} <span class="external-mark" aria-hidden="true">↗</span>
              </a>
            </h1>
            <StatusTag v-if="report.published" tone="ok">已发布</StatusTag>
            <StatusTag v-else tone="warn">待复核</StatusTag>
          </div>
          <div class="meta-row report-meta">
            <span class="mono">{{ report.bv }}</span>
            <span class="tag">{{ report.seed_type_label || report.seed_type }}</span>
            <span>批次 <strong>{{ report.batch }}</strong></span>
            <span v-if="report.up">{{ report.up }}</span>
            <span v-if="report.pubdate">发布于 {{ formatDate(report.pubdate) }}</span>
          </div>
          <p class="ai-disclaimer"><strong>AI 研判，仅供参考，经人工复核后发布</strong></p>
        </header>

        <div v-if="!report.published" class="status-banner status-warn" role="status">
          该批次结论尚未发布：<strong>结论与趋势</strong>待组长复核后才会展示；下方风险分与缺陷为待复核稿，仅供内部预览。
        </div>

        <section class="risk-hero" :class="riskClass(report.risk_level_key)">
          <div class="risk-hero-score">
            <p class="section-kicker">翻车风险分</p>
            <RiskBadge :score="report.risk_score" :level="report.risk_level" :level-key="report.risk_level_key" size="lg" />
            <p class="risk-hint-line">{{ report.risk_level_hint }}</p>
            <p class="credibility-line">可信度 <strong>{{ Number(report.credibility).toFixed(3) }}</strong></p>
            <p class="small-note">{{ validSummary }}</p>
          </div>
          <div class="risk-hero-conclusion">
            <p class="section-kicker">一句话结论</p>
            <p v-if="report.published" class="conclusion-text">{{ report.conclusion }}</p>
            <p v-else class="conclusion-placeholder">结论待组长复核后发布。当前批次仅展示风险评分与缺陷证据，供复核预览。</p>
            <p v-if="report.sample_insufficient" class="sample-warning">样本不足，结论仅供参考</p>
          </div>
        </section>

        <section v-if="report.published" class="panel trend-panel">
          <h2 class="section-title">时间演化 <small>本期 vs 上期</small></h2>
          <div v-if="trendEntries.length" class="trend-list">
            <div v-for="t in trendEntries" :key="t.code" class="trend-line" :class="arrowClass(t.direction)">
              <span class="trend-name">{{ t.name }}</span>
              <span class="trend-numbers">{{ t.prev }} → {{ t.curr }}</span>
              <span class="trend-arrow" aria-hidden="true">{{ directionArrow(t.direction) }}</span>
              <span class="trend-note">{{ t.note }}</span>
            </div>
          </div>
          <p v-else class="muted">暂无上期对比数据。</p>
        </section>

        <section class="panel defects-panel">
          <div class="section-head">
            <h2 class="section-title">硬件缺陷清单</h2>
            <span class="muted">按严重度（提及量 × 权重归一分档）降序 · 共 {{ report.defects.length }} 项</span>
          </div>
          <EmptyBox v-if="!report.defects.length" title="本期未发现达到阈值的硬件缺陷标签" text="可结合样本量与可信度谨慎解读；不代表产品一定没有缺陷。" />
          <div v-else class="defect-list">
            <article v-for="(d, index) in report.defects" :key="d.pain_code" class="defect-card" :class="'defect-' + (d.severity_key || 'low')">
              <div class="defect-head">
                <div class="defect-title">
                  <span class="defect-rank">{{ String(index + 1).padStart(2, '0') }}</span>
                  <div>
                    <h3>{{ d.name }}</h3>
                    <span class="mono muted">{{ d.pain_code }}</span>
                  </div>
                </div>
                <div class="defect-badges">
                  <span :class="['severity-badge', severityClass(d.severity_key)]">严重度 {{ d.severity }}</span>
                  <span class="tag">权重档 {{ d.weight_tier === 'high' ? '高' : d.weight_tier === 'mid' ? '中' : '低' }}</span>
                </div>
              </div>
              <p class="defect-stats">
                <strong>提及 {{ d.mention }} 条</strong>
                <span>占比 {{ formatPercent(d.rate) }}（占有效样本）</span>
              </p>
              <blockquote class="defect-excerpt"><span v-if="d.excerpt">{{ d.excerpt }}</span><span v-else class="muted">暂无摘录</span></blockquote>
              <button type="button" class="btn btn-ghost btn-sm evidence-toggle" :aria-expanded="evidence[d.pain_code] && evidence[d.pain_code].open ? 'true' : 'false'" @click="toggleEvidence(d.pain_code)">
                {{ evidence[d.pain_code] && evidence[d.pain_code].open ? '收起证据链' : '展开证据链' }}
              </button>

              <div v-if="evidence[d.pain_code] && evidence[d.pain_code].open" class="evidence-panel">
                <LoadingBox v-if="evidence[d.pain_code].loading && !evidence[d.pain_code].items.length" text="正在读取原评论证据…" />
                <ErrorBox v-else-if="evidence[d.pain_code].error" :message="evidence[d.pain_code].error" retry-label="重试" @retry="fetchEvidence(d.pain_code, false)" />
                <EmptyBox v-else-if="evidence[d.pain_code].loaded && !evidence[d.pain_code].items.length" title="暂无证据条目" />
                <template v-else>
                  <p class="evidence-summary">共 <strong>{{ evidence[d.pain_code].total }}</strong> 条证据；证据原文只读，脱敏用户标识由哈希末 4 位生成。</p>
                  <article v-for="item in evidence[d.pain_code].items" :key="item.rpid" class="evidence-item">
                    <header class="evidence-meta">
                      <span class="user-pill">{{ item.user }}</span>
                      <time>{{ item.date }}</time>
                      <span class="muted mono">#{{ item.rpid }}</span>
                      <span v-if="item.low_weight" class="tag tag-warn">低权重 {{ item.weight }}</span>
                      <span v-if="item.is_up_reply" class="tag">UP主</span>
                      <span class="tag">置信度 {{ Number(item.conf).toFixed(2) }}</span>
                      <span v-if="item.like" class="muted">赞 {{ item.like }}</span>
                    </header>
                    <p class="evidence-content"><MarkText :content="item.content" :spans="item.spans" /></p>
                    <details v-if="item.sub_replies && item.sub_replies.length" class="sub-replies">
                      <summary>追评 {{ item.sub_replies.length }} 条（楼中楼上下文）</summary>
                      <div v-for="sub in item.sub_replies" :key="sub.rpid" class="sub-reply">
                        <div class="evidence-meta">
                          <span class="user-pill">{{ sub.user }}</span>
                          <time>{{ sub.date }}</time>
                          <span class="muted mono">#{{ sub.rpid }}</span>
                          <span v-if="sub.is_up_reply" class="tag">UP主</span>
                        </div>
                        <p>{{ sub.content }}</p>
                      </div>
                    </details>
                  </article>
                  <div v-if="evidence[d.pain_code].loading" class="muted">正在加载更多…</div>
                  <button v-else-if="evidence[d.pain_code].next" type="button" class="btn btn-ghost btn-sm" @click="loadMore(d.pain_code)">加载更多证据</button>
                  <p v-else-if="evidence[d.pain_code].loaded" class="muted">已展示全部证据。</p>
                </template>
              </div>
            </article>
          </div>
        </section>

        <section class="method-note panel">
          <h2 class="section-title">读报告口径</h2>
          <ul class="method-list">
            <li>硬缺陷只看「负面情感 + 命中痛点关键词」的评论；「不缠毛」「没有漏水」等否定与疑问句不计入缺陷。</li>
            <li>水军/软广评论保留在证据链中，但参与统计时权重 0.2；有效样本 N = 总评论 − 水军 − 软广。</li>
            <li>风险分只用于本页研判展示，不是质量检测结论；请结合原文证据与人工复核意见阅读。</li>
          </ul>
          <p class="ai-disclaimer">{{ report.ai_footer }}</p>
        </section>
      </template>
    </section>
  `,
};

export const MachinesPage = {
  components: { RiskBadge, LoadingBox, EmptyBox, ErrorBox },
  data() {
    return { loading: true, error: '', items: [] };
  },
  mounted() {
    document.title = '机型对比 · 石头扫地机器人避坑研判';
    this.load();
  },
  methods: {
    painName,
    severityClass,
    async load() {
      this.loading = true;
      this.error = '';
      try {
        const data = await api.get('/api/v1/machines');
        this.items = data.items || [];
      } catch (err) {
        this.error = err.message || String(err);
      } finally {
        this.loading = false;
      }
    },
  },
  template: `
    <section class="page">
      <header class="page-header">
        <p class="eyebrow">P2 · 机型视角</p>
        <h1>机型对比</h1>
        <p class="lede">按机型汇总已发布的视频研判，按风险分降序排列。机型级风险分由同机型各视频的计数口径合并后重算，不是对视频分数做简单平均；机型来自后台人工映射。</p>
      </header>
      <LoadingBox v-if="loading" text="正在汇总机型研判…" />
      <ErrorBox v-else-if="error" :message="error" retry-label="重新加载" @retry="load" />
      <EmptyBox v-else-if="!items.length" title="暂无机型可对比" text="请先在后台为视频维护「BV→机型」映射，并确保至少有一个已发布批次。" />
      <div v-else class="table-wrap panel">
        <table class="data-table machines-table">
          <thead>
            <tr>
              <th>机型</th>
              <th>研判视频数</th>
              <th>风险分</th>
              <th>TOP3 痛点</th>
              <th>售后表现摘要</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in items" :key="m.machine">
              <td class="machine-cell">
                <strong>{{ m.machine }}</strong>
                <div class="bv-links">
                  <a v-for="bv in m.bv_list" :key="bv" :href="'/report/' + bv" class="mono link-chip">{{ bv }}</a>
                </div>
              </td>
              <td>{{ m.video_count }}</td>
              <td>
                <RiskBadge :score="m.risk_score" :level="m.risk_level" :level-key="m.risk_level_key" size="sm" />
                <div class="small-note">可信度 {{ Number(m.credibility).toFixed(3) }}<span v-if="m.sample_insufficient"> · 样本不足</span></div>
              </td>
              <td>
                <ol class="top-defects">
                  <li v-for="d in m.top_defects" :key="d.pain_code">
                    <span class="defect-name">{{ d.name }}</span>
                    <span :class="['severity-dot', severityClass(d.severity_key)]">{{ d.severity }}</span>
                    <span class="muted">提及 {{ d.mention }} 条</span>
                  </li>
                  <li v-if="!m.top_defects.length" class="muted">暂无集中痛点</li>
                </ol>
              </td>
              <td class="after-sale-cell">{{ m.after_sale_summary }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <footer class="page-footnote">AI 研判，仅供参考，经人工复核后发布。仅统计已发布批次的结论。</footer>
    </section>
  `,
};

export const GuidePage = {
  components: { LoadingBox, EmptyBox, ErrorBox },
  data() {
    return { loading: true, error: '', items: [], selected: route.query.pain_code || '' };
  },
  computed: {
    filtered() {
      if (!this.selected) return this.items;
      return this.items.filter((item) => item.pain_code === this.selected);
    },
    options() {
      return this.items.map((item) => ({ code: item.pain_code, name: item.name }));
    },
  },
  mounted() {
    document.title = '避坑指南 · 石头扫地机器人避坑研判';
    this.load();
  },
  methods: {
    async load() {
      this.loading = true;
      this.error = '';
      try {
        const data = await api.get('/api/v1/guide');
        this.items = data.items || [];
      } catch (err) {
        this.error = err.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    weightLabel(tier) {
      if (tier === 'high') return '高权重';
      if (tier === 'mid') return '中权重';
      return '低权重';
    },
  },
  template: `
    <section class="page">
      <header class="page-header">
        <p class="eyebrow">P3 · 按痛点聚合</p>
        <h1>避坑指南</h1>
        <p class="lede">按 pain_code 汇总「购买前怎么验」「售后注意什么」以及证据来自哪些已发布视频。内容经组长审核后发布；示例文案仅用于演示。</p>
      </header>
      <div class="filter-bar">
        <label for="guide-filter" class="filter-label">按痛点筛选</label>
        <select id="guide-filter" v-model="selected" class="select-control">
          <option value="">全部痛点（{{ items.length }}）</option>
          <option v-for="opt in options" :key="opt.code" :value="opt.code">{{ opt.name }}</option>
        </select>
      </div>
      <LoadingBox v-if="loading" text="正在加载避坑指南…" />
      <ErrorBox v-else-if="error" :message="error" retry-label="重新加载" @retry="load" />
      <EmptyBox v-else-if="!filtered.length" title="暂无已发布的指南条目" text="请组长审核 guide 数据并将 status 置为 published，或切换其他痛点。" />
      <div v-else class="guide-list">
        <article v-for="item in filtered" :key="item.pain_code" class="guide-card panel">
          <header class="guide-head">
            <div>
              <h2>{{ item.name }}</h2>
              <span class="mono muted">{{ item.pain_code }}</span>
            </div>
            <span class="tag">{{ weightLabel(item.weight_tier) }}</span>
          </header>
          <div class="guide-cols">
            <section>
              <h3>购买前怎么验</h3>
              <ul class="check-list">
                <li v-for="(tip, i) in item.before_purchase" :key="'b' + i">{{ tip }}</li>
              </ul>
            </section>
            <section>
              <h3>售后注意什么</h3>
              <ul class="check-list">
                <li v-for="(tip, i) in item.after_sale" :key="'a' + i">{{ tip }}</li>
              </ul>
            </section>
          </div>
          <div class="advice-box">
            <span class="advice-label">一句话建议</span>
            <p>{{ item.advice }}</p>
          </div>
          <div class="guide-evidence">
            <h3>证据来自哪些视频</h3>
            <div v-if="item.evidence_bvs && item.evidence_bvs.length" class="evidence-bv-list">
              <a v-for="ev in item.evidence_bvs" :key="ev.bv" :href="'/report/' + ev.bv" class="evidence-bv-link">
                <span class="link-title">{{ ev.title || ev.bv }}</span>
                <span class="muted mono">{{ ev.bv }} · 批次 {{ ev.batch }}</span>
              </a>
            </div>
            <p v-else class="muted">暂无已发布视频证据。</p>
          </div>
        </article>
      </div>
      <footer class="page-footnote">AI 研判，仅供参考，经人工复核后发布。</footer>
    </section>
  `,
};

export const NotFoundPage = {
  template: `
    <section class="page">
      <EmptyBox title="页面不存在" text="你访问的地址没有对应页面。">
        <a href="/" class="btn btn-primary">回到报告列表</a>
      </EmptyBox>
    </section>
  `,
};
