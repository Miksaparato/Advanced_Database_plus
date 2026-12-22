// 应用入口：全局导航 + 路由视图 + 页脚 + toast。零构建，浏览器直接加载 ES module。

import { createApp, computed } from './vue.js';
import { initRouter, matchReport, navigate, route } from './router.js';
import { toastState, hideToast } from './ui.js';
import { ReportListPage, ReportPage, MachinesPage, GuidePage, NotFoundPage } from './pages-public.js';
import { AdminPage } from './pages-admin.js';

const App = {
  components: { ReportListPage, ReportPage, MachinesPage, GuidePage, AdminPage, NotFoundPage },
  setup() {
    const currentView = computed(() => {
      const path = route.path;
      if (path === '/' || path === '/videos') return ReportListPage;
      if (matchReport(path)) return ReportPage;
      if (path === '/machines') return MachinesPage;
      if (path === '/guide') return GuidePage;
      if (path === '/admin') return AdminPage;
      return NotFoundPage;
    });
    const navItems = [
      { href: '/', label: '研判报告', match: (p) => p === '/' || p === '/videos' || /^\/report\//.test(p) },
      { href: '/machines', label: '机型对比', match: (p) => p === '/machines' },
      { href: '/guide', label: '避坑指南', match: (p) => p === '/guide' },
      { href: '/admin', label: '人工后台', match: (p) => p === '/admin' },
    ];
    const goHome = () => navigate('/');
    return { currentView, navItems, route, toastState, hideToast, goHome };
  },
  template: `
    <div class="app-shell">
      <header class="site-header">
        <div class="site-header-inner">
          <a class="brand" href="/" aria-label="回到报告列表">
            <span class="brand-mark" aria-hidden="true">石</span>
            <span class="brand-text">
              <strong>石头扫地机器人</strong>
              <small>评论区售后痛点与避坑研判</small>
            </span>
          </a>
          <nav class="site-nav" aria-label="主导航">
            <a v-for="item in navItems" :key="item.href" :href="item.href" :class="['nav-link', item.match(route.path) ? 'active' : '']">{{ item.label }}</a>
          </nav>
        </div>
      </header>

      <main class="site-main">
        <component :is="currentView" :key="route.fullPath"></component>
      </main>

      <footer class="site-footer">
        <div class="site-footer-inner">
          <p><strong>AI 研判，仅供参考，经人工复核后发布。</strong> 数据仅用于本项目研究，不对外商用；页面不含明文 UID、昵称与城市。</p>
          <p class="footer-small">数据源仅限种子 BV 白名单视频的评论区 / 楼中楼 / 弹幕 · 报告型页面，无图表大屏 · 成员 B/C 交付</p>
        </div>
      </footer>

      <div v-if="toastState.visible" :class="['toast', 'toast-' + toastState.type]" role="status" aria-live="polite">
        <span>{{ toastState.message }}</span>
        <button type="button" class="toast-close" aria-label="关闭提示" @click="hideToast">×</button>
      </div>
    </div>
  `,
};

initRouter();
createApp(App).mount('#app');
