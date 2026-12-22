// 无依赖 history 路由：支持 /、/report/:bv、/machines、/guide、/admin。

import { reactive } from './vue.js';

export const route = reactive({
  path: '/',
  query: {},
  hash: '',
  fullPath: '/',
});

function parseLocation() {
  const query = {};
  for (const [key, value] of new URLSearchParams(window.location.search).entries()) {
    query[key] = value;
  }
  route.path = window.location.pathname || '/';
  route.query = query;
  route.hash = window.location.hash || '';
  route.fullPath = route.path + window.location.search;
}

export function matchReport(path) {
  const result = /^\/report\/([^/]+)\/?$/.exec(path);
  return result ? decodeURIComponent(result[1]) : null;
}

export function navigate(to, { replace = false } = {}) {
  const url = new URL(to, window.location.origin);
  const next = url.pathname + url.search + url.hash;
  if (replace) {
    window.history.replaceState({}, '', next);
  } else {
    window.history.pushState({}, '', next);
  }
  parseLocation();
  if (!url.hash) {
    window.scrollTo({ top: 0, behavior: 'auto' });
  }
}

export function initRouter() {
  parseLocation();
  window.addEventListener('popstate', parseLocation);
  document.addEventListener('click', (event) => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    const anchor = event.target && event.target.closest ? event.target.closest('a') : null;
    if (!anchor) return;
    if (anchor.target === '_blank' || anchor.hasAttribute('download') || anchor.hasAttribute('data-native')) return;
    const href = anchor.getAttribute('href') || '';
    if (!href.startsWith('/') || href.startsWith('//')) return;
    event.preventDefault();
    if (href.startsWith('/#')) {
      window.location.hash = href.slice(1);
      return;
    }
    navigate(href);
  });
}

export function goToVideo(bv) {
  navigate(`/report/${encodeURIComponent(bv)}`);
}
