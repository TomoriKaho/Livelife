<script>
// 本页面的路由、标题与强调色在本文件维护，路由自动读取。
export const pageMeta = {
  "key": "onboarding",
  "id": "D-01",
  "title": "初次见面",
  "placeholder": "登录、授权与兴趣引导",
  "label": "WELCOME",
  "eyebrow": "HELLO, CAMPUS LIFE",
  "icon": "spark",
  "accent": "pink",
  "shell": "focus",
  "back": false
};
</script>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { authState, readAuthToken, safeReturnTo } from '../api/auth';
import AccountStep from './onboarding/AccountStep.vue';
import PersonalizationSettings from './more/PersonalizationSettings.vue';
import { refreshPreferences } from '../state/preferences';
const router = useRouter(), route = useRoute();
// 只回跳本站“我的”系列目标；外链、协议相对地址等一律回落到地图。
const destination = computed(() => safeReturnTo(route.query.returnTo) ?? '/map');
const step = ref(0), accountMode = ref('login'), flowError = ref('');
let mounted = true;
onBeforeUnmount(() => { mounted = false; });
async function focusHeading() {
  await nextTick();
  if (!mounted) return;
  const heading = document.getElementById('onboarding-title');
  heading?.setAttribute('tabindex', '-1'); heading?.focus({ preventScroll: true });
}
onMounted(focusHeading);
watch(step, focusHeading);
async function onLogin(result) {
  const revision = authState.revision, token = readAuthToken();
  flowError.value = '';
  if (result?.registered) { step.value = 1; return; }
  const prefs = await refreshPreferences();
  if (!mounted || revision !== authState.revision || token !== readAuthToken()) return;
  if (prefs && !prefs.onboarding_completed) step.value = 1;
  else { if (!prefs) flowError.value = '暂时无法读取引导状态，可在“我的”中补充偏好。'; void router.replace(destination.value); }
}
function finish() { void router.replace(destination.value); }
</script>

<template>
  <div class="onboarding">
    <div class="onboarding-body">
      <AccountStep v-if="step === 0" v-model:mode="accountMode" @login="onLogin" />
      <section v-else class="first-preferences"><h1 id="onboarding-title" tabindex="-1">让校园生活更合你心意</h1>
        <p>选择可以跳过，也能以后在“我的”中修改。权限不会因完成引导而自动授权。</p>
        <PersonalizationSettings section="interests" onboarding @saved="finish" />
      </section>
      <button v-if="destination !== '/map'" class="cancel-login" type="button" @click="router.replace('/more')">{{ step === 0 ? '暂不登录，返回“我的”' : '返回“我的”，稍后完成设置' }}</button>
      <p v-if="flowError" role="alert">{{ flowError }}</p>
    </div>
  </div>
</template>

<style scoped>
.onboarding {
  position: relative;
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: calc(8px + var(--safe-top)) 17px calc(8px + var(--safe-bottom));
  background-color: var(--shell-paper);
}
.onboarding-body { position: relative; flex: 1; min-height: 0; overflow-x: clip; overflow-y: auto; }
.cancel-login { display: block; min-height: 44px; margin: 10px auto 0; padding: 8px 12px; border: 0; background: transparent; color: var(--muted); font-size: 13px; text-decoration: underline; text-underline-offset: 3px; }
.step-pane.has-chrome { padding-top: 48px; }
.onboarding-mast,
.onboarding-actions { position: absolute; z-index: 2; left: 17px; right: 17px; }
.onboarding-mast { top: calc(12px + var(--safe-top)); }
.onboarding-actions { bottom: calc(8px + var(--safe-bottom)); }
.slide-left-enter-active,
.slide-left-leave-active,
.slide-right-enter-active,
.slide-right-leave-active { transition: transform .32s ease; }
.slide-left-leave-active,
.slide-right-leave-active { position: absolute; top: 0; left: 0; width: 100%; }
.slide-left-enter-from { transform: translateX(100%); }
.slide-left-leave-to { transform: translateX(-100%); }
.slide-right-enter-from { transform: translateX(-100%); }
.slide-right-leave-to { transform: translateX(100%); }
.is-sliding { pointer-events: none; }
.dock-enter-active,
.dock-leave-active,
.mast-enter-active,
.mast-leave-active { transition: transform .32s ease; }
.dock-enter-from,
.dock-leave-to,
.mast-enter-from,
.mast-leave-to { transform: translateX(100%); }
.dock-leave-active { position: absolute; left: 17px; right: 17px; bottom: calc(8px + var(--safe-bottom)); }
.mast-leave-active { position: absolute; left: 17px; right: 17px; top: calc(12px + var(--safe-top)); }
@media (prefers-reduced-motion: reduce) {
  .slide-left-enter-active,
  .slide-left-leave-active,
  .slide-right-enter-active,
  .slide-right-leave-active,
  .dock-enter-active,
  .dock-leave-active,
  .mast-enter-active,
  .mast-leave-active { transition: none; }
}
.onboarding-actions { display: flex; flex-direction: column; align-items: center; padding-top: 6px; }
.primary { width: 100%; min-height: 52px; margin-top: 2px; padding: 12px 18px; display: flex; align-items: center; justify-content: center; gap: 8px; background: transparent; border: 0; font-size: 18px; }
.forward { width: 18px; height: 18px; transform: rotate(-90deg); }
.back-step { min-height: 44px; margin-top: 2px; padding: 8px 12px; border: 0; background: transparent; color: var(--ink); font-size: 14px; display: inline-flex; align-items: center; gap: 4px; }
.back-step :deep(.icon) { width: 16px; height: 16px; }
.skip, .skip-spacer { min-height: 44px; margin-top: 2px; }
.skip { padding: 8px 12px; border: 0; background: transparent; color: var(--muted); font-size: 13px; text-decoration: underline; text-underline-offset: 3px; }
@media (max-width: 359px) {
  .onboarding { padding-left: 15px; padding-right: 15px; }
  .onboarding-mast, .onboarding-actions, .dock-leave-active, .mast-leave-active { left: 15px; right: 15px; }
  .primary { font-size: 16px; }
}
</style>
