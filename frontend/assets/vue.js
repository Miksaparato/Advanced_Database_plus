// vue.global.prod.js 通过 <script defer> 加载到全局 Vue；这里统一 re-export，
// 让其它 ES module 使用同一套 API，同时保持前端零构建。
const Vue = window.Vue;
if (!Vue) {
  throw new Error('Vue global bundle 未加载：请检查 /vendor/vue.global.prod.js');
}
export const {
  createApp,
  reactive,
  ref,
  computed,
  watch,
  watchEffect,
  onMounted,
  onBeforeUnmount,
  inject,
  provide,
  nextTick,
} = Vue;
