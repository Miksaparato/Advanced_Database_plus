// 公共 UI 小组件、枚举中文名、格式化函数与全局 toast。
// 约束：全部是文字/徽章/列表；不引入任何图表库或 canvas 图表。

import { reactive, ref } from './vue.js';

export const PAIN_NAMES = {
  BASESTATION_LEAK: '基站漏水/渗水',
  OBSTACLE_FAIL: '避障翻车',
  HAIR_TANGLE: '缠毛/毛发',
  CLEAN_WEAK: '清洁力不足',
  NOISE: '噪音/异响',
  NAV_ISSUE: '建图/导航',
  AFTERSALE_DISPUTE: '售后扯皮',
  WARRANTY_DENY: '保修拒保',
  REPAIR_COST: '维修/配件贵',
  QUALITY_FAULT: '故障/停摆',
  PRICE_BACKSTAB: '降价/营销',
  OTHER: '其他',
};

export const PAIN_CHOICES = Object.entries(PAIN_NAMES).map(([code, name]) => ({ code, name }));

export const SEED_TYPE_NAMES = {
  review: '评测横评',
  unboxing: '开箱上手',
  followup: '追评/长期使用/售后踩坑',
};

export const SENTIMENT_NAMES = { neg: '负面', pos: '正面', neutral: '中性' };
export const AD_TYPE_NAMES = { promote: '带货促销', deride: '竞品抹黑', guide: '私域/导流' };
export const REVIEW_STATUS_NAMES = {
  pending: '待复核',
  accepted: '已采纳',
  modified: '已改判',
  dismissed: '已删除误标',
};
export const REASON_NAMES = {
  low_conf: '置信度低',
  shill_suspect: '疑似水军',
  ad_review: '疑似软广',
};
export const PUBLISH_STATUS_NAMES = {
  published: '已发布',
  pending_review: '待复核',
};

export function painName(code) {
  return PAIN_NAMES[code] || code;
}

export function riskClass(key) {
  if (key === 'high') return 'risk-high';
  if (key === 'mid') return 'risk-mid';
  return 'risk-low';
}

export function severityClass(key) {
  return `severity-${key || 'low'}`;
}

export function formatPercent(value, digits = 1) {
  const number = Number(value || 0);
  return `${(number * 100).toFixed(digits)}%`;
}

export function formatDate(seconds) {
  if (!seconds) return '—';
  const date = new Date(Number(seconds) * 1000);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleDateString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' });
}

export function formatDateTime(iso) {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso);
  return date.toLocaleString('zh-CN', { hour12: false });
}

export function directionArrow(direction) {
  if (direction === 'up') return '↑';
  if (direction === 'down') return '↓';
  return '→';
}

export function arrowClass(direction) {
  if (direction === 'up') return 'trend-up';
  if (direction === 'down') return 'trend-down';
  return 'trend-flat';
}

// ------------------------------------------------------------------ toast
export const toastState = reactive({ visible: false, message: '', type: 'info' });
let toastTimer = null;

export function showToast(message, type = 'info') {
  toastState.message = message;
  toastState.type = type;
  toastState.visible = true;
  if (toastTimer) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toastState.visible = false;
  }, type === 'error' ? 5000 : 3000);
}

export function hideToast() {
  toastState.visible = false;
}

// ------------------------------------------------------------------ components
export const RiskBadge = {
  name: 'RiskBadge',
  props: {
    score: { type: [Number, String], default: null },
    level: { type: String, default: '' },
    levelKey: { type: String, default: 'low' },
    size: { type: String, default: 'md' },
    hint: { type: String, default: '' },
  },
  computed: {
    cls() {
      return ['risk-badge', riskClass(this.levelKey), this.size === 'lg' ? 'risk-badge-lg' : ''];
    },
    text() {
      if (this.score === null || this.score === undefined) return this.level || '暂无';
      return `${this.level || ''} ${this.score}`;
    },
  },
  template: `
    <span :class="cls" :title="hint || level">
      <span class="risk-dot" aria-hidden="true"></span>
      <span>{{ text }}</span>
      <small v-if="hint && size !== 'sm'" class="risk-hint">{{ hint }}</small>
    </span>
  `,
};

export const LoadingBox = {
  props: { text: { type: String, default: '正在加载…' } },
  template: `<div class="state-box loading-box" role="status"><span class="spinner" aria-hidden="true"></span>{{ text }}</div>`,
};

export const EmptyBox = {
  props: { title: { type: String, default: '暂无内容' }, text: { type: String, default: '' } },
  template: `
    <div class="state-box empty-box">
      <strong>{{ title }}</strong>
      <p v-if="text">{{ text }}</p>
      <slot></slot>
    </div>
  `,
};

export const ErrorBox = {
  props: { message: { type: String, default: '加载失败' }, retryLabel: { type: String, default: '' } },
  emits: ['retry'],
  template: `
    <div class="state-box error-box" role="alert">
      <strong>出错了</strong>
      <p>{{ message }}</p>
      <button v-if="retryLabel" type="button" class="btn btn-ghost btn-sm" @click="$emit('retry')">{{ retryLabel }}</button>
    </div>
  `,
};

export const MarkText = {
  name: 'MarkText',
  props: {
    content: { type: String, default: '' },
    spans: { type: Array, default: () => [] },
  },
  computed: {
    segments() {
      const text = this.content || '';
      const valid = (this.spans || [])
        .filter((span) => Number.isInteger(span.start) && Number.isInteger(span.end) && span.start >= 0 && span.end <= text.length && span.start < span.end)
        .slice()
        .sort((a, b) => a.start - b.start);
      const merged = [];
      for (const span of valid) {
        const last = merged[merged.length - 1];
        if (last && span.start < last.end) {
          last.end = Math.max(last.end, span.end);
        } else {
          merged.push({ start: span.start, end: span.end });
        }
      }
      const pieces = [];
      let cursor = 0;
      for (const span of merged) {
        if (span.start > cursor) pieces.push({ text: text.slice(cursor, span.start), mark: false });
        pieces.push({ text: text.slice(span.start, span.end), mark: true });
        cursor = span.end;
      }
      if (cursor < text.length) pieces.push({ text: text.slice(cursor), mark: false });
      return pieces;
    },
  },
  template: `<span class="marked-text"><template v-for="(piece, index) in segments" :key="index"><mark v-if="piece.mark">{{ piece.text }}</mark><template v-else>{{ piece.text }}</template></template></span>`,
};

export const StatusTag = {
  props: { tone: { type: String, default: 'neutral' } },
  template: `<span :class="['tag', 'tag-' + tone]"><slot></slot></span>`,
};

export function useAsyncLoader(loader) {
  const state = reactive({ loading: false, error: '', data: null });
  async function load() {
    state.loading = true;
    state.error = '';
    try {
      state.data = await loader();
    } catch (err) {
      state.error = err && err.message ? err.message : String(err);
    } finally {
      state.loading = false;
    }
  }
  return { state, load };
}
