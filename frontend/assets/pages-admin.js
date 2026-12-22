// P4 人工复核后台：复核队列 / 结论发布 / 种子 BV / 机型映射 / 批次触发。
// v1 管理接口不带鉴权，部署时需置于内网或反向代理鉴权之后（见 docs/DEPLOYMENT.md）。

import { api } from './api.js';
import { route, navigate } from './router.js';
import {
  RiskBadge,
  LoadingBox,
  EmptyBox,
  ErrorBox,
  StatusTag,
  PAIN_CHOICES,
  SEED_TYPE_NAMES,
  SENTIMENT_NAMES,
  AD_TYPE_NAMES,
  REVIEW_STATUS_NAMES,
  REASON_NAMES,
  PUBLISH_STATUS_NAMES,
  painName,
  formatDateTime,
  showToast,
} from './ui.js';

const PUBLISH_FILTERS = [
  { value: 'all', label: '全部' },
  { value: 'pending_review', label: '待复核' },
  { value: 'published', label: '已发布' },
];

const REVIEW_STATUS_FILTERS = [
  { value: 'pending', label: '待复核' },
  { value: 'accepted', label: '已采纳' },
  { value: 'modified', label: '已改判' },
  { value: 'dismissed', label: '已删除误标' },
  { value: 'all', label: '全部' },
];

// ------------------------------------------------------------------ 结论发布
const AdminReports = {
  components: { RiskBadge, LoadingBox, EmptyBox, ErrorBox, StatusTag },
  data() {
    return { loading: true, error: '', items: [], status: 'all', busy: '', publishFilters: PUBLISH_FILTERS };
  },
  mounted() {
    this.load();
  },
  methods: {
    formatDateTime,
    painName,
    seedLabel(type) {
      return SEED_TYPE_NAMES[type] || type || '';
    },
    statusLabel(status) {
      return PUBLISH_STATUS_NAMES[status] || status;
    },
    async load() {
      this.loading = true;
      this.error = '';
      try {
        const data = await api.get('/api/v1/admin/reports', { status: this.status });
        this.items = data.items || [];
      } catch (err) {
        this.error = err.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    setStatus(value) {
      if (this.status === value) return;
      this.status = value;
      this.load();
    },
    trendLines(agg) {
      return Object.entries(agg.trend || {}).map(([code, value]) => ({ code, name: painName(code), ...value }));
    },
    async togglePublish(item) {
      const action = item.publish_status === 'published' ? 'unpublish' : 'publish';
      if (action === 'unpublish' && !window.confirm('确认撤回该批次的发布？撤回后前台将看不到 conclusion 与 trend。')) return;
      if (action === 'publish' && !window.confirm('确认已人工复核该批次的 conclusion / trend 并发布？')) return;
      this.busy = `${item.bv}|${item.batch}`;
      try {
        const result = await api.post(`/api/v1/admin/reports/${encodeURIComponent(item.bv)}/${item.batch}/publish`, { action, reviewer: 'lead' });
        showToast(result.message || '操作成功', 'success');
        await this.load();
      } catch (err) {
        showToast(err.message || '操作失败', 'error');
      } finally {
        this.busy = '';
      }
    },
  },
  template: `
    <div class="admin-pane">
      <div class="filter-bar">
        <div class="chip-group" role="group" aria-label="发布状态筛选">
          <button v-for="f in publishFilters" :key="f.value" type="button" :class="['chip-btn', status === f.value ? 'active' : '']" @click="setStatus(f.value)">{{ f.label }}</button>
        </div>
        <span class="muted">发布后前台 /report 与 /machines 才会展示该批次的结论与趋势；改判后聚合会自动回到待复核。</span>
      </div>
      <LoadingBox v-if="loading" text="正在加载批次聚合…" />
      <ErrorBox v-else-if="error" :message="error" retry-label="重新加载" @retry="load" />
      <EmptyBox v-else-if="!items.length" title="暂无批次" />
      <div v-else class="admin-card-list">
        <article v-for="item in items" :key="item.bv + '|' + item.batch" class="panel admin-report-card">
          <header class="admin-card-head">
            <div>
              <h3><a :href="'/report/' + item.bv" class="title-link">{{ item.title || item.bv }}</a></h3>
              <div class="meta-row">
                <span class="mono">{{ item.bv }}</span>
                <span>批次 {{ item.batch }}</span>
                <span class="tag">{{ seedLabel(item.seed_type) }}</span>
                <StatusTag :tone="item.publish_status === 'published' ? 'ok' : 'warn'">{{ statusLabel(item.publish_status) }}</StatusTag>
                <span class="muted">计算于 {{ formatDateTime(item.computed_at) }}</span>
                <span v-if="item.reviewer">复核人 {{ item.reviewer }}</span>
              </div>
            </div>
            <div class="admin-card-actions">
              <RiskBadge :score="item.risk_score" :level="item.risk_level" :level-key="item.risk_level_key" size="sm" />
              <button type="button" class="btn btn-sm" :class="item.publish_status === 'published' ? 'btn-ghost' : 'btn-primary'" :disabled="busy === item.bv + '|' + item.batch" @click="togglePublish(item)">
                {{ busy === item.bv + '|' + item.batch ? '处理中…' : (item.publish_status === 'published' ? '撤回发布' : '复核通过并发布') }}
              </button>
            </div>
          </header>
          <p class="admin-conclusion">{{ item.conclusion }}</p>
          <div v-if="trendLines(item).length" class="trend-list admin-trend">
            <div v-for="t in trendLines(item)" :key="t.code" class="trend-line" :class="'trend-' + (t.direction || 'flat')">
              <span class="trend-name">{{ t.name }}</span>
              <span class="trend-numbers">{{ t.prev }} → {{ t.curr }}</span>
              <span class="trend-note">{{ t.note }}</span>
            </div>
          </div>
          <p class="small-note">可信度 {{ Number(item.credibility).toFixed(3) }} · 有效样本 {{ item.factors ? item.factors.valid_n : '-' }} · <a :href="'/report/' + item.bv + '?batch=' + item.batch" class="inline-link">查看该批次前台报告</a></p>
        </article>
      </div>
    </div>
  `,
};

// ------------------------------------------------------------------ 复核队列
const AdminQueue = {
  components: { LoadingBox, EmptyBox, ErrorBox, StatusTag },
  data() {
    return {
      loading: true,
      error: '',
      items: [],
      batches: [],
      batch: '',
      status: 'pending',
      busy: '',
      visibleLimit: 20,
      editing: {},
      editingCode: {},
      statusFilters: REVIEW_STATUS_FILTERS,
      painChoices: PAIN_CHOICES,
    };
  },
  mounted() {
    this.loadBatches();
    this.load();
  },
  computed: {
    visibleItems() {
      return this.items.slice(0, this.visibleLimit);
    },
  },
  methods: {
    painName,
    formatDateTime,
    sentimentName(sentiment) {
      return SENTIMENT_NAMES[sentiment] || sentiment;
    },
    adTypeName(adType) {
      return AD_TYPE_NAMES[adType] || adType || '';
    },
    reasonName(reason) {
      return REASON_NAMES[reason] || reason;
    },
    statusName(status) {
      return REVIEW_STATUS_NAMES[status] || status;
    },
    formatScore(value) {
      const n = Number(value);
      return Number.isFinite(n) ? n.toFixed(2) : String(value);
    },
    async loadBatches() {
      try {
        const data = await api.get('/api/v1/admin/reports', { status: 'all' });
        this.batches = Array.from(new Set((data.items || []).map((it) => it.batch))).sort().reverse();
      } catch (err) {
        // 批次下拉失败不阻塞队列加载
      }
    },
    async load() {
      this.loading = true;
      this.error = '';
      try {
        const data = await api.get('/api/v1/admin/review-queue', { batch: this.batch || null, status: this.status });
        this.items = data.items || [];
        this.visibleLimit = 20;
      } catch (err) {
        this.error = err.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    setStatus(value) {
      if (this.status === value) return;
      this.status = value;
      this.load();
    },
    startEdit(item) {
      this.editing[item.rpid] = true;
      const current = item.labels && item.labels.pain_codes && item.labels.pain_codes.length ? item.labels.pain_codes[0] : 'NONE';
      this.editingCode[item.rpid] = current;
    },
    cancelEdit(item) {
      this.editing[item.rpid] = false;
    },
    async callReview(item, action, painCode) {
      const key = `${item.batch}|${item.rpid}`;
      this.busy = key;
      try {
        const result = await api.post('/api/v1/admin/review', {
          rpid: item.rpid,
          batch: item.batch,
          action,
          pain_code: painCode || null,
          reviewer: 'lead',
        });
        showToast(result.message || '已提交复核', 'success');
        this.editing[item.rpid] = false;
        await this.load();
        await this.loadBatches();
      } catch (err) {
        showToast(err.message || '复核失败', 'error');
      } finally {
        this.busy = '';
      }
    },
    accept(item) {
      return this.callReview(item, 'accept', null);
    },
    override(item) {
      const code = this.editingCode[item.rpid];
      if (!code) {
        showToast('请选择要改判的 pain_code', 'error');
        return;
      }
      return this.callReview(item, 'override', code);
    },
    removeTag(item) {
      if (!window.confirm('确认删除该条 AI 缺陷标签？原评论会保留，只是不再计入缺陷统计；该批次聚合会重算并回到待复核。')) return;
      return this.callReview(item, 'delete', null);
    },
    labelsOf(item) {
      return item.labels || {};
    },
  },
  template: `
    <div class="admin-pane">
      <div class="filter-bar">
        <label class="filter-field">批次
          <select v-model="batch" class="select-control" @change="load">
            <option value="">全部批次</option>
            <option v-for="b in batches" :key="b" :value="b">{{ b }}</option>
          </select>
        </label>
        <div class="chip-group" role="group" aria-label="复核状态筛选">
          <button v-for="f in statusFilters" :key="f.value" type="button" :class="['chip-btn', status === f.value ? 'active' : '']" @click="setStatus(f.value)">{{ f.label }}</button>
        </div>
        <button type="button" class="btn btn-ghost btn-sm" @click="load">刷新</button>
      </div>
      <p class="small-note">按钮说明：<strong>采纳</strong> = 保持 AI 标签；<strong>改判</strong> = 写入新的 pain_code 并即时重算聚合；<strong>删除</strong> = 清空该条缺陷标签（不删除原评论）。改判后需在「结论发布」重新复核发布。</p>
      <LoadingBox v-if="loading" text="正在加载复核队列…" />
      <ErrorBox v-else-if="error" :message="error" retry-label="重新加载" @retry="load" />
      <EmptyBox v-else-if="!items.length" title="当前筛选条件下没有复核项" text="试试切换批次或状态；剩余低置信度 / 疑似水军 / 疑似软广评论会出现在这里。" />
      <div v-else class="admin-card-list">
        <article v-for="item in visibleItems" :key="item.batch + '|' + item.rpid" class="panel review-card">
          <header class="admin-card-head">
            <div class="meta-row">
              <span class="mono">#{{ item.rpid }}</span>
              <span>批次 {{ item.batch }}</span>
              <a v-if="item.bv" :href="'/report/' + item.bv" class="inline-link mono">{{ item.bv }}</a>
              <StatusTag :tone="item.status === 'pending' ? 'warn' : (item.status === 'dismissed' ? 'muted' : 'ok')">{{ statusName(item.status) }}</StatusTag>
              <span class="tag">置信度 {{ formatScore(item.conf) }}</span>
              <span v-for="reason in (item.reasons || [])" :key="reason" class="tag tag-warn">{{ reasonName(reason) }}</span>
            </div>
          </header>
          <p class="review-content">{{ item.content }}</p>
          <div class="label-chips">
            <span class="label-caption">AI 标签</span>
            <span class="tag" :class="labelsOf(item).sentiment === 'neg' ? 'tag-danger' : 'tag-muted'">情感：{{ sentimentName(labelsOf(item).sentiment) }}</span>
            <span v-for="code in (labelsOf(item).pain_codes || [])" :key="code" class="tag tag-pain">{{ painName(code) }}</span>
            <span v-if="!(labelsOf(item).pain_codes || []).length" class="tag tag-muted">无痛点标签</span>
            <span class="tag">水军分 {{ formatScore(labelsOf(item).shill_score) }}</span>
            <span v-if="labelsOf(item).is_ad" class="tag tag-warn">疑似软广 · {{ adTypeName(labelsOf(item).ad_type) }}</span>
            <span class="tag">统计权重 {{ labelsOf(item).weight }}</span>
          </div>
          <div v-if="item.status === 'pending'" class="review-actions">
            <button type="button" class="btn btn-primary btn-sm" :disabled="busy === item.batch + '|' + item.rpid" @click="accept(item)">采纳</button>
            <button type="button" class="btn btn-ghost btn-sm" :disabled="busy === item.batch + '|' + item.rpid" @click="startEdit(item)">改判 pain_code</button>
            <button type="button" class="btn btn-danger-ghost btn-sm" :disabled="busy === item.batch + '|' + item.rpid" @click="removeTag(item)">删除误标</button>
            <span v-if="busy === item.batch + '|' + item.rpid" class="muted">正在提交…</span>
          </div>
          <div v-if="editing[item.rpid]" class="override-row">
            <label class="filter-field">改判为
              <select v-model="editingCode[item.rpid]" class="select-control">
                <option v-for="opt in painChoices" :key="opt.code" :value="opt.code">{{ opt.name }}（{{ opt.code }}）</option>
                <option value="NONE">NONE · 清空痛点标签</option>
              </select>
            </label>
            <button type="button" class="btn btn-primary btn-sm" :disabled="busy === item.batch + '|' + item.rpid" @click="override(item)">确认改判</button>
            <button type="button" class="btn btn-ghost btn-sm" @click="cancelEdit(item)">取消</button>
          </div>
          <p v-if="item.status !== 'pending' && item.reviewer" class="small-note">处理人 {{ item.reviewer }} · {{ formatDateTime(item.reviewed_at) }}<span v-if="item.resolution"> · 结果 pain_codes：{{ (item.resolution.resulting_pain_codes || []).join(', ') || '（空）' }}</span></p>
        </article>
        <div v-if="items.length > visibleLimit" class="load-more-row">
          <span class="muted">已显示 {{ visibleItems.length }} / {{ items.length }} 条</span>
          <button type="button" class="btn btn-ghost btn-sm" @click="visibleLimit += 20">再显示 20 条</button>
        </div>
      </div>
    </div>
  `,
};

// ------------------------------------------------------------------ 种子 BV
const AdminSeeds = {
  components: { LoadingBox, EmptyBox, ErrorBox },
  data() {
    return {
      loading: true,
      error: '',
      items: [],
      busy: false,
      form: { bv: '', seed_type: 'followup', title: '' },
      seedTypes: [
        { value: 'review', label: '评测横评' },
        { value: 'unboxing', label: '开箱上手' },
        { value: 'followup', label: '追评/长期/售后踩坑' },
      ],
    };
  },
  mounted() {
    this.load();
  },
  methods: {
    seedName(type) {
      return SEED_TYPE_NAMES[type] || type;
    },
    async load() {
      this.loading = true;
      this.error = '';
      try {
        const data = await api.get('/api/v1/admin/seed-bvs');
        this.items = data.items || [];
      } catch (err) {
        this.error = err.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    async add() {
      const bv = this.form.bv.trim();
      if (!/^BV1[0-9A-Za-z]{9}$/.test(bv)) {
        showToast('BV 号格式应为 BV1 开头 + 9 位字母数字（共 12 位）', 'error');
        return;
      }
      this.busy = true;
      try {
        const result = await api.post('/api/v1/admin/seed-bvs', {
          bv,
          seed_type: this.form.seed_type,
          title: this.form.title.trim(),
          enabled: true,
        });
        showToast(`已保存种子 BV：${result.item.bv}`, 'success');
        this.form.bv = '';
        this.form.title = '';
        await this.load();
      } catch (err) {
        showToast(err.message || '保存失败', 'error');
      } finally {
        this.busy = false;
      }
    },
    async remove(item) {
      if (!window.confirm(`确认从白名单移除 ${item.bv}？`)) return;
      this.busy = true;
      try {
        await api.delete(`/api/v1/admin/seed-bvs/${encodeURIComponent(item.bv)}`);
        showToast(`已移除 ${item.bv}`, 'success');
        await this.load();
      } catch (err) {
        showToast(err.message || '移除失败', 'error');
      } finally {
        this.busy = false;
      }
    },
  },
  template: `
    <div class="admin-pane">
      <div class="panel notice-panel">
        <strong>种子 BV 白名单</strong>
        <span>由组长维护，成员不得私自扩量；新 BV 需群里审核后加入。当前为本地白名单数据，正式抓取/入库由成员 A 的采集任务消费。</span>
      </div>
      <form class="form-grid panel" @submit.prevent="add">
        <label>BV 号 <input v-model="form.bv" class="text-control" placeholder="BV1xxxxxxxxx" maxlength="12" required /></label>
        <label>seed_type
          <select v-model="form.seed_type" class="select-control">
            <option v-for="opt in seedTypes" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
          </select>
        </label>
        <label class="grow">标题（可选）<input v-model="form.title" class="text-control" placeholder="不填则使用已入库视频标题" maxlength="200" /></label>
        <button type="submit" class="btn btn-primary" :disabled="busy">加入 / 更新白名单</button>
      </form>
      <LoadingBox v-if="loading" text="正在加载种子 BV…" />
      <ErrorBox v-else-if="error" :message="error" retry-label="重新加载" @retry="load" />
      <EmptyBox v-else-if="!items.length" title="白名单为空" />
      <div v-else class="table-wrap panel">
        <table class="data-table">
          <thead><tr><th>BV 号</th><th>seed_type</th><th>标题</th><th>状态</th><th></th></tr></thead>
          <tbody>
            <tr v-for="item in items" :key="item.bv">
              <td class="mono">{{ item.bv }}</td>
              <td>{{ seedName(item.seed_type) }}</td>
              <td>{{ item.title || '—' }}</td>
              <td>{{ item.enabled === false ? '停用' : '启用' }}</td>
              <td><button type="button" class="btn btn-danger-ghost btn-sm" :disabled="busy" @click="remove(item)">移除</button></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  `,
};

// ------------------------------------------------------------------ 机型映射
const AdminMachines = {
  components: { LoadingBox, EmptyBox, ErrorBox },
  data() {
    return { loading: true, error: '', items: [], drafts: {}, busy: '' };
  },
  mounted() {
    this.load();
  },
  methods: {
    async load() {
      this.loading = true;
      this.error = '';
      try {
        const data = await api.get('/api/v1/admin/machine-map');
        this.items = data.items || [];
        const drafts = {};
        for (const item of this.items) drafts[item.bv] = item.machine || '';
        this.drafts = drafts;
      } catch (err) {
        this.error = err.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    async save(item) {
      const machine = (this.drafts[item.bv] || '').trim();
      if (!machine) {
        showToast('机型名不能为空', 'error');
        return;
      }
      this.busy = item.bv;
      try {
        await api.put(`/api/v1/admin/machine-map/${encodeURIComponent(item.bv)}`, { machine });
        showToast(`已保存 ${item.bv} → ${machine}`, 'success');
        await this.load();
      } catch (err) {
        showToast(err.message || '保存失败', 'error');
      } finally {
        this.busy = '';
      }
    },
    async remove(item) {
      if (!window.confirm(`确认删除 ${item.bv} 的机型映射？`)) return;
      this.busy = item.bv;
      try {
        await api.delete(`/api/v1/admin/machine-map/${encodeURIComponent(item.bv)}`);
        showToast('已删除映射', 'success');
        await this.load();
      } catch (err) {
        showToast(err.message || '删除失败', 'error');
      } finally {
        this.busy = '';
      }
    },
  },
  template: `
    <div class="admin-pane">
      <div class="panel notice-panel">
        <strong>BV → 机型 人工映射</strong>
        <span>v1 不做自动识别。P2 机型对比只使用人工映射且已发布的最新批次。</span>
      </div>
      <LoadingBox v-if="loading" text="正在加载机型映射…" />
      <ErrorBox v-else-if="error" :message="error" retry-label="重新加载" @retry="load" />
      <EmptyBox v-else-if="!items.length" title="暂无视频" />
      <div v-else class="table-wrap panel">
        <table class="data-table machine-map-table">
          <thead><tr><th>视频</th><th>BV 号</th><th>机型</th><th></th></tr></thead>
          <tbody>
            <tr v-for="item in items" :key="item.bv">
              <td>{{ item.title || '—' }}</td>
              <td class="mono">{{ item.bv }}</td>
              <td><input v-model="drafts[item.bv]" class="text-control" placeholder="例如 P10 / G20S / V20" maxlength="60" /></td>
              <td class="row-actions">
                <button type="button" class="btn btn-primary btn-sm" :disabled="busy === item.bv" @click="save(item)">保存</button>
                <button v-if="item.mapped" type="button" class="btn btn-danger-ghost btn-sm" :disabled="busy === item.bv" @click="remove(item)">删除</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  `,
};

// ------------------------------------------------------------------ 批次触发
const AdminTrigger = {
  components: { LoadingBox, EmptyBox, ErrorBox },
  data() {
    return {
      loading: true,
      error: '',
      triggers: [],
      busy: false,
      form: { batch: '', bvs: '' },
    };
  },
  mounted() {
    this.load();
  },
  methods: {
    formatDateTime,
    async load() {
      this.loading = true;
      this.error = '';
      try {
        const data = await api.get('/api/v1/admin/triggers');
        this.triggers = data.items || [];
      } catch (err) {
        this.error = err.message || String(err);
      } finally {
        this.loading = false;
      }
    },
    async trigger() {
      this.busy = true;
      try {
        const payload = {
          batch: this.form.batch.trim() || null,
          bvs: this.form.bvs.trim() ? this.form.bvs.trim().split(',').map((s) => s.trim()).filter(Boolean) : null,
          requested_by: 'lead',
        };
        const result = await api.post('/api/v1/admin/batches/trigger', payload);
        showToast(result.message || '触发请求已入队', 'success');
        this.form.bvs = '';
        await this.load();
      } catch (err) {
        showToast(err.message || '触发失败', 'error');
      } finally {
        this.busy = false;
      }
    },
  },
  template: `
    <div class="admin-pane">
      <div class="panel notice-panel">
        <strong>批次触发（采集 + job1→job4）</strong>
        <span>当前仅把触发请求持久化入队；真正启动爬虫/Spark 作业由成员 A 的调度器消费 trigger 记录后完成（接口与文件契约见交接文档）。</span>
      </div>
      <form class="form-grid panel" @submit.prevent="trigger">
        <label>批次 batch <input v-model="form.batch" class="text-control" placeholder="yyyyMMdd（留空用今天）" maxlength="8" /></label>
        <label class="grow">指定 BV（可选，逗号分隔；留空=全部启用白名单）<input v-model="form.bvs" class="text-control" placeholder="BV1xxxxxxxxx,BV1xxxxxxxxx" /></label>
        <button type="submit" class="btn btn-primary" :disabled="busy">{{ busy ? '提交中…' : '触发批次' }}</button>
      </form>
      <LoadingBox v-if="loading" text="正在加载触发记录…" />
      <ErrorBox v-else-if="error" :message="error" retry-label="重新加载" @retry="load" />
      <EmptyBox v-else-if="!triggers.length" title="暂无触发请求" text="提交后会出现在这里，状态初始为 queued，等待成员 A 消费。" />
      <div v-else class="admin-card-list">
        <article v-for="trigger in triggers" :key="trigger.id" class="panel trigger-card">
          <div class="meta-row">
            <span class="mono">{{ trigger.id }}</span>
            <span>批次 <strong>{{ trigger.batch }}</strong></span>
            <span class="tag tag-warn">{{ trigger.status }}</span>
            <span class="muted">{{ formatDateTime(trigger.requested_at) }}</span>
            <span class="muted">发起人 {{ trigger.requested_by }}</span>
          </div>
          <p class="trigger-bvs">目标 BV：{{ trigger.bvs && trigger.bvs.length ? trigger.bvs.join('、') : '（全部启用白名单）' }}</p>
          <p class="small-note">{{ trigger.note }}</p>
        </article>
      </div>
    </div>
  `,
};

// ------------------------------------------------------------------ Admin 容器
const TABS = [
  { key: 'queue', label: '复核队列', component: AdminQueue },
  { key: 'reports', label: '结论发布', component: AdminReports },
  { key: 'seeds', label: '种子 BV', component: AdminSeeds },
  { key: 'machines', label: '机型映射', component: AdminMachines },
  { key: 'trigger', label: '批次触发', component: AdminTrigger },
];

export const AdminPage = {
  data() {
    const requested = route.query.tab || 'queue';
    return { tabs: TABS, activeTab: TABS.some((tab) => tab.key === requested) ? requested : 'queue' };
  },
  computed: {
    activeComponent() {
      const tab = TABS.find((t) => t.key === this.activeTab);
      return tab ? tab.component : AdminQueue;
    },
    activeLabel() {
      const tab = TABS.find((t) => t.key === this.activeTab);
      return tab ? tab.label : '';
    },
  },
  mounted() {
    document.title = '人工复核后台 · 石头扫地机器人避坑研判';
  },
  methods: {
    switchTab(key) {
      navigate(`/admin?tab=${key}`);
    },
  },
  template: `
    <section class="page admin-page">
      <header class="page-header">
        <p class="eyebrow">P4 · 人工复核后台</p>
        <h1>人工复核后台 <small>当前：{{ activeLabel }}</small></h1>
        <p class="lede">维护复核队列、发布结论、管理种子 BV 白名单与机型映射、提交批次触发。v1 管理接口未内置鉴权，部署时请放在内网或反代鉴权之后。</p>
      </header>
      <nav class="tabs" role="tablist" aria-label="后台功能">
        <button v-for="tab in tabs" :key="tab.key" type="button" role="tab" :aria-selected="activeTab === tab.key ? 'true' : 'false'" :class="['tab-btn', activeTab === tab.key ? 'active' : '']" @click="switchTab(tab.key)">{{ tab.label }}</button>
      </nav>
      <component :is="activeComponent" :key="activeTab"></component>
    </section>
  `,
};
