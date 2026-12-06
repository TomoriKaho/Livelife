<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { RouterView, useRoute, useRouter } from 'vue-router';
import IconSprite from './components/IconSprite.vue';
import AppHeader from './components/AppHeader.vue';
import PageHeading from './components/PageHeading.vue';
import PageFooter from './components/PageFooter.vue';
import BottomNav from './components/BottomNav.vue';
import { startLocationTracking, stopLocationTracking } from './platform/location-tracker';
import { refreshPreferences, preferenceState } from './state/preferences';
import { startNotificationSync, synchronizeNotifications } from './platform/notifications';
import { favorites } from './state/favorites';

const route = useRoute();
const router = useRouter();
const page = computed(() => route.meta);
const focusShell = computed(() => page.value.shell === 'focus');
const main = ref(null);
const heading = ref(null);

function goBack() {
  if (router.options.history.state.back) router.back();
  else router.replace('/map');
}
function showNotification() { void router.push('/notifications'); }
let stopNotifications;
watch(() => preferenceState.revision, () => { void synchronizeNotifications().catch(() => {}); });
watch(() => JSON.stringify(favorites.state.saved), () => { void synchronizeNotifications().catch(() => {}); });
function updateTitle() { document.title = `${page.value.title || '手机端设计'} · PKU LiveLife`; }
watch(() => route.fullPath, async () => {
  updateTitle();
  await nextTick();
  if (main.value) main.value.scrollTop = 0;
  if (heading.value) heading.value.focusTitle();
  else document.getElementById('page-title')?.focus({ preventScroll: true });
});
onMounted(() => {
  updateTitle();
  void startLocationTracking();
  void refreshPreferences();
  stopNotifications = startNotificationSync(id => { void router.push({ path: '/detail', query: { id } }); });
});
onBeforeUnmount(() => {
  void stopLocationTracking();
  stopNotifications?.();
});
</script>

<template>
  <IconSprite />
  <div v-sketch class="phone-shell">
    <AppHeader v-if="!focusShell" :class="{ 'map-header': page.key === 'map' }" @notify="showNotification" />
    <main id="main-content" ref="main" class="page-main" :class="{ 'is-focus': focusShell, 'immersive-main': page.immersive, 'map-main': page.key === 'map' }">
      <PageHeading v-if="!focusShell && !page.customHeading && page.heading !== false" ref="heading" :page="page" @back="goBack" />
      <RouterView />
      <PageFooter v-if="!focusShell && !page.immersive && page.footer !== false" />
    </main>
    <BottomNav v-if="!focusShell" :active="page.nav" />
  </div>
</template>
