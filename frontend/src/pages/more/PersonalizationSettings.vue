<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import { authState, readAuthToken } from '../../api/auth';
import { personalRequest } from '../../api/personalization';
import { defaultPreferences, identityOptions, preferenceState, refreshPreferences, savePreferences } from '../../state/preferences';
import { notificationStatus, requestReminderPermission, synchronizeNotifications } from '../../platform/notifications';

const props = defineProps<{ section: 'interests' | 'notifications'; onboarding?: boolean }>();
const emit = defineEmits<{ saved: [] }>();
const draft = reactive(defaultPreferences()), tags = ref<string[]>([]), catalogue = ref<{ tag: string; label: string }[]>([]);
const loading = ref(true), busy = ref(false), error = ref('');
let generation = 0;
async function load() {
  const current = ++generation;
  loading.value = true; error.value = '';
  catalogue.value = []; tags.value = []; Object.assign(draft, defaultPreferences());
  try {
    if (!readAuthToken()) throw new Error('请先登录，再保存自己的兴趣和通知偏好。');
    const prefs = await refreshPreferences();
    if (current !== generation) return;
    if (!prefs) throw new Error(preferenceState.error || '偏好读取失败。');
    const [options, profile] = await Promise.all([personalRequest<{ tag: string; label: string }[]>('/profile/interests'), personalRequest<{ interests: string[] }>('/profile/me')]);
    if (current !== generation) return;
    catalogue.value = options; tags.value = [...profile.interests]; Object.assign(draft, prefs);
  } catch (cause) { if (current === generation) error.value = cause instanceof Error ? cause.message : '无法读取设置。'; }
  finally { if (current === generation) loading.value = false; }
}
async function permission() { if (draft.reminders) { try { await requestReminderPermission(); } catch { notificationStatus.value = '无法请求系统通知权限，应用内通知仍可使用。'; } } }
async function save(skip = false) {
  if (busy.value) return;
  const revision = authState.revision;
  const current = generation;
  busy.value = true; error.value = '';
  try {
    await savePreferences(skip ? { onboarding_completed: true } : props.section === 'interests' ? {
      identity: draft.identity, personalized: draft.personalized, direction: draft.direction,
      use_identity: draft.use_identity, use_interests: draft.use_interests, interests: [...tags.value],
      ...(props.onboarding ? { onboarding_completed: true } : {}),
    } : { reminders: draft.reminders, recommendations: draft.recommendations, advance_minutes: draft.advance_minutes, quiet: draft.quiet });
    if (revision !== authState.revision || current !== generation) return;
    emit('saved');
    void synchronizeNotifications().catch(() => { notificationStatus.value = '偏好已保存，设备提醒同步失败，请联网后重试。'; });
  } catch (cause) { if (revision === authState.revision) error.value = cause instanceof Error ? cause.message : '保存失败，请重试。'; }
  finally { if (revision === authState.revision) busy.value = false; }
}
onMounted(load);
watch(() => authState.revision, () => { busy.value = false; void load(); });
onBeforeUnmount(() => { generation++; });
</script>
<template>
  <section class="personal-settings" :aria-busy="loading || busy">
    <p v-if="loading" role="status">正在读取账号偏好…</p>
    <p v-if="error" role="alert">{{ error }}<button type="button" @click="load">重新读取设置</button></p>
    <form v-if="!loading && catalogue.length" @submit.prevent="save()">
      <fieldset :disabled="busy">
        <template v-if="section === 'interests'">
          <p>选喜欢的，也留一点新发现。以下内容都可以跳过，以后随时修改。</p>
          <label>校园身份（自述，可不填写）<select v-model="draft.identity"><option v-for="option in identityOptions" :key="option.id" :value="option.id">{{ option.label }}</option></select></label>
          <label class="check"><input v-model="draft.personalized" type="checkbox">个性化推荐</label>
          <p v-if="!draft.personalized">关闭后使用通用候选，之前选择的兴趣仍为你保留。</p>
          <div class="interest-grid"><label v-for="tag in catalogue" :key="tag.tag" v-sketch class="sketch"><input v-model="tags" type="checkbox" :value="tag.tag" :disabled="!draft.personalized">{{ tag.label }}</label></div>
          <label>推荐方向<select v-model="draft.direction" :disabled="!draft.personalized"><option value="interest">兴趣优先</option><option value="explore">多些新发现</option></select></label>
          <label class="check"><input v-model="draft.use_identity" type="checkbox" :disabled="!draft.personalized">允许推荐使用校园身份</label>
          <label class="check"><input v-model="draft.use_interests" type="checkbox" :disabled="!draft.personalized">允许推荐使用兴趣标签</label>
          <p>身份不代表资格认证，活动参加条件以原文为准。不会收集性别或院系。</p>
        </template>
        <template v-else>
          <label class="check"><input v-model="draft.reminders" type="checkbox" @change="permission">收藏活动提醒</label>
          <p>仅为有明确开始时刻的收藏安排 Android 本地提醒；网页提供应用内通知。</p>
          <label>提前多久提醒<select v-model.number="draft.advance_minutes" :disabled="!draft.reminders"><option :value="15">15分钟</option><option :value="30">30分钟</option><option :value="60">1小时</option></select></label>
          <label class="check"><input v-model="draft.recommendations" type="checkbox">应用内兴趣推荐通知</label>
          <label class="check"><input v-model="draft.quiet" type="checkbox">夜间免打扰（北京时间22:00—08:00）</label>
          <p>夜间提醒顺延至08:00；若活动已开始，则不补发开始提醒。</p>
          <p role="status">{{ notificationStatus }}</p>
          <p>本期没有远程系统推送。离线或完全退出期间，活动变更需下次联网打开后同步；系统节电可能导致提醒延迟。</p>
          <button type="button" @click="requestReminderPermission">检查或申请系统通知权限</button>
        </template>
        <button v-sketch class="save sketch" data-pencil="yellow" type="submit">{{ busy ? '正在保存…' : '保存设置' }}</button>
        <button v-if="onboarding" type="button" @click="save(true)">暂时跳过</button>
      </fieldset>
    </form>
  </section>
</template>
<style scoped>
.personal-settings { min-width: 0; }fieldset { border: 0; padding: 0; margin: 0; display: grid; gap: 14px; min-width: 0; }
label { display: grid; gap: 8px; font-size: 14px; line-height: 1.7; }.check { display: flex; align-items: center; min-height: 44px; gap: 10px; }
select { width: 100%; min-width: 0; padding: 12px; background: transparent; font: inherit; color: var(--ink); border: 1px solid var(--muted); border-radius: 10px; }
p { font-size: 13px; color: var(--muted); line-height: 1.7; overflow-wrap: anywhere; margin: 4px 0; }.interest-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 10px; }
.interest-grid label { padding: 12px; display: flex; align-items: center; gap: 8px; }button { min-height: 44px; padding: 12px 16px; color: var(--ink); background: transparent; font: inherit; }.save { margin: 10px 4px; }
</style>
