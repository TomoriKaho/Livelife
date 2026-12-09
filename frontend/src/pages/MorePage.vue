<script>
export const pageMeta = {
  key: 'more', id: 'D-07', title: '我的', placeholder: '个人资料、兴趣与设置',
  label: 'MORE', eyebrow: '', icon: 'user', accent: 'yellow', nav: 'more',
  back: false, heading: false, footer: false, immersive: true,
};
</script>

<script setup>
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, reactive, ref, toRefs, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { browsingCampus } from '../data/campus';
import { registerBackHandler } from '../platform/android-navigation';
import { locationEnabled, locationTrackingState, setLocationEnabled, restartLocationTracking } from '../platform/location-tracker';
import { createProfileEditor, avatarOptions } from '../state/profile-editor';
import { fetchProfile, readAccessToken, updateProfile } from '../api/profile';
import ElasticList from './agent/ElasticList.vue';
import FavoritesList from './more/FavoritesList.vue';
import FeedbackForm from './more/FeedbackForm.vue';
import { favorites } from '../state/favorites';
import { interests } from './onboarding/options.js';
import { preferenceState, refreshPreferences, identityOptions } from '../state/preferences';
import PersonalizationSettings from './more/PersonalizationSettings.vue';
import OnboardingIcon from './onboarding/OnboardingIcon.vue';
import ProfileAvatar from './more/ProfileAvatar.vue';
import MoreIcon from './more/MoreIcon.vue';
import PreferenceSwitch from './more/PreferenceSwitch.vue';
import { initialProfile, menuItems, titles } from './more/demo.js';
import { authState, restoreSession, changePassword, clearSession, deleteAccount, logout as logoutAccount } from '../api/auth';
import { accountPane, accountPanes } from '../api/auth-return';

const showInternalTools = import.meta.env.VITE_INTERNAL_TOOLS === 'true';
const HelloConnectionTest = showInternalTools
  ? defineAsyncComponent(() => import('./more/HelloConnectionTest.vue'))
  : null;

// Public help may open immediately; account panels restore only after auth/data checks.
const router = useRouter(), route = useRoute(), root = ref(null), pane = ref(route.query.pane === 'help' ? 'help' : 'home');
const paneTrail = [];
// 会话令牌由账户系统（#65）写入；没有令牌时不发受保护请求，界面进入登录引导而不是样例身份。
const hasSession = ref(Boolean(readAccessToken()));
// 初始档案只保留头像与空文案：读取完成前不把演示昵称、简介当成账号资料。
const editor = createProfileEditor({ read: fetchProfile, write: updateProfile }, () => `${authState.revision}:${readAccessToken()}`, { ...initialProfile, nickname: '', bio: '' });
editor.state = reactive(editor.state);
const { loading: profileLoading, loaded: profileLoaded, error: profileError, saving: profileSaving, saveError: profileSaveError, interests: selectedInterests } = toRefs(editor.state);
/** guest 未登录；loading 恢复会话或读取资料；error 读取失败可重试；ready 可使用账号功能。 */
const sessionStatus = computed(() => {
  if (!hasSession.value) return 'guest';
  if (profileError.value) return 'error';
  return profileLoaded.value && !profileLoading.value ? 'ready' : 'loading';
});
const canEditProfile = computed(() => sessionStatus.value === 'ready' && !profileSaving.value);
const profile = editor.state.profile, profileDraft = editor.state.draft;
const pickedInterests = computed(() => interests.filter(item => selectedInterests.value.includes(item.id)));
const prefs = computed(() => preferenceState.value);
const identityLabel = computed(() => identityOptions.find(item => item.id === preferenceState.value.identity)?.label || '暂不填写');
onMounted(() => { void refreshPreferences(); });
const locationStatus = computed(() => ({ disabled: '应用定位已关闭', idle: '等待定位', locating: '正在获取位置…', located: '已获得位置', 'permission-denied': '系统位置权限未授予，请授权后重试', unavailable: '系统定位未开启或暂不可用', timeout: '定位超时，请重试', unsupported: '此设备暂不支持定位' }[locationTrackingState.value]));
const notice = ref('');
let noticeTimer;
const deleteOpen = ref(false), deletePassword = ref(''), deleteError = ref(''), deleting = ref(false);
const passwordOpen = ref(false), currentPassword = ref(''), newPassword = ref(''), confirmPassword = ref(''), passwordError = ref(''), changingPassword = ref(false);
let passwordGeneration = 0;
const favoritesSummary = computed(() => {
  void authState.revision;
  if (!readAccessToken()) return '登录后查看自己的收藏';
  if (favorites.state.error) return '收藏加载失败，点击重试';
  if (!favorites.state.loaded) return '正在读取收藏…';
  return `收藏 ${favorites.state.total} 个活动 · ${favorites.state.counts.upcoming} 个待开始`;
});
onMounted(() => { if (readAccessToken()) void favorites.load(); });
watch(() => authState.revision, () => { if (readAccessToken()) void favorites.load(); });
function notify(text) { clearTimeout(noticeTimer); notice.value = text; noticeTimer = setTimeout(() => { notice.value = ''; }, 2400); }
const authPanes = new Set(accountPanes);
let guiding = false;
/** 受保护面板统一走登录引导；只回跳“我的”站内目标，不渲染可提交的游客编辑器。 */
async function requestLogin(paneId = 'home') {
  if (guiding) return;
  guiding = true;
  const returnTo = paneId === 'home' || paneId === 'account' ? '/more' : `/more?pane=${paneId}`;
  // 先退回普通首页：带着受保护 pane 的 query 返回时不会再次触发引导，避免来回循环。
  paneTrail.length = 0; pane.value = 'home';
  try {
    if (route.query.pane) await router.replace('/more');
    if (mounted && route.path === '/more') await router.push({ path: '/onboarding', query: { returnTo } });
  } finally { guiding = false; }
}
const panelFromQuery = value => value === 'help' ? 'help' : accountPane(value);
function restorePane() {
  const target = panelFromQuery(route.query.pane);
  if (!target || target === pane.value) return;
  if (authPanes.has(target) && !hasSession.value) { void requestLogin(target); return; }
  if (target === 'profile') { if (!canEditProfile.value) return; editor.begin(); }
  pane.value = target;
}
watch(() => route.query.pane, (value, previous) => {
  if (!panelFromQuery(value) && pane.value === panelFromQuery(previous)) { editor.cancel(); pane.value = 'home'; }
  restorePane();
});
function open(id) {
  if (id === pane.value) return;
  if (authPanes.has(id) && !hasSession.value) { requestLogin(id); return; }
  if ((id === 'profile' || id === 'interests') && !canEditProfile.value) return;
  paneTrail.push(pane.value);
  if (id === 'profile') editor.begin();
  pane.value = id;
  if (authPanes.has(id)) void router.replace({ path: '/more', query: { pane: id } });
}
function goBack() { if (pane.value === 'profile' && profileSaving.value) return; if (pane.value === 'profile') editor.cancel(); pane.value = paneTrail.pop() || 'home'; if (route.query.pane) router.replace('/more'); }
const removeNativeBack = registerBackHandler(() => {
  if (pane.value === 'home') return false;
  goBack();
  return true;
});
onBeforeUnmount(removeNativeBack);
function forgetSession(message) {
  hasSession.value = false;
  clearSession();
  profileError.value = '';
  editor.reset();
  notify(message);
}
let mounted = true;
onBeforeUnmount(() => { mounted = false; });
async function loadProfile() {
  if (!hasSession.value) return;
  const identity = `${authState.revision}:${readAccessToken()}`;
  if (!authState.user) {
    profileLoading.value = true;
    const user = await restoreSession();
    if (!mounted || identity !== `${authState.revision}:${readAccessToken()}`) return;
    if (!user) { profileLoading.value = false; profileError.value = '暂时无法恢复登录状态，请重试。'; return; }
  }
  const result = await editor.load();
  if (result && !result.ok && result.status === 401) forgetSession('登录状态已失效，请重新登录。');
  else if (result?.ok) {
    restorePane();
    await nextTick();
    if (mounted && document.activeElement === document.body) root.value?.querySelector('h1')?.focus({ preventScroll: true });
  }
}
onMounted(loadProfile);
// 直接打开受保护子面板（如 #/more?pane=favorites）时先进入登录引导，不展示半登录界面。
onMounted(restorePane);
onMounted(() => nextTick(() => { if (pane.value === 'home') root.value?.querySelector('h1')?.focus({ preventScroll: true }); }));
watch(() => authState.revision, () => {
  const hadSession = hasSession.value;
  hasSession.value = Boolean(readAccessToken()); editor.reset(); clearTimeout(noticeTimer); notice.value = '';
  deleteOpen.value = false; deletePassword.value = ''; deleteError.value = ''; deleting.value = false;
  if (authPanes.has(pane.value) || accountPane(route.query.pane)) {
    paneTrail.length = 0; pane.value = 'home'; void router.replace('/more');
  }
  if (hasSession.value) { void loadProfile(); void refreshPreferences(); }
  else if (hadSession) notify('登录状态已失效，请重新登录。');
}, { flush: 'sync' });
onBeforeUnmount(() => editor.reset());
async function saveProfile() {
  if (!canEditProfile.value || !profileDraft.nickname.trim()) return;
  if (await editor.save()) {
    paneTrail.length = 0; pane.value = 'home'; notify('资料已保存');
    void router.replace('/more');
  }
}
async function interestsSaved() {
  const revision = authState.revision;
  paneTrail.length = 0; pane.value = 'home';
  await router.replace('/more');
  if (!mounted || revision !== authState.revision) return;
  void loadProfile(); notify('兴趣与推荐偏好已保存');
}
async function signOut() {
  const revision = authState.revision;
  let failed = false;
  try { await logoutAccount(); }
  catch { failed = true; }
  if (!mounted || authState.revision !== revision + 1 || readAccessToken()) return;
  paneTrail.length = 0; pane.value = 'home';
  notify(failed ? '已在本地退出；服务器会话将在过期后失效' : '已退出登录');
}
function resetPasswordForm() {
  passwordGeneration++; changingPassword.value = false;
  passwordOpen.value = false; currentPassword.value = ''; newPassword.value = ''; confirmPassword.value = ''; passwordError.value = '';
}
watch(() => authState.revision, () => {
  const wasOpen = passwordOpen.value;
  resetPasswordForm();
  if (wasOpen && !readAccessToken()) notify('登录状态已失效，请重新登录后修改密码');
}, { flush: 'sync' });
onBeforeUnmount(resetPasswordForm);
function openPassword() { resetPasswordForm(); passwordOpen.value = true; }
function cancelPassword() { resetPasswordForm(); }
async function submitPassword() {
  if (changingPassword.value) return;
  const token = readAccessToken(), revision = authState.revision;
  if (!token || !authState.user) { resetPasswordForm(); return; }
  passwordError.value = '';
  if (!currentPassword.value) { passwordError.value = '请输入当前密码。'; return; }
  if (newPassword.value.length < 10 || newPassword.value.length > 128) { passwordError.value = '新密码需为 10–128 位。'; return; }
  if (newPassword.value !== confirmPassword.value) { passwordError.value = '两次输入的新密码不一致。'; return; }
  if (newPassword.value === currentPassword.value) { passwordError.value = '新密码不能与当前密码相同。'; return; }
  changingPassword.value = true;
  const generation = ++passwordGeneration;
  const isCurrent = () => mounted && generation === passwordGeneration
    && revision === authState.revision && token === readAccessToken();
  try {
    await changePassword(currentPassword.value, newPassword.value);
    if (!isCurrent()) return;
    resetPasswordForm();
    notify('密码已修改，其他设备上的登录已撤销');
  } catch (error) {
    if (isCurrent()) passwordError.value = error instanceof Error ? error.message : '修改失败，请稍后重试。';
  } finally {
    if (isCurrent()) changingPassword.value = false;
  }
}
function openDelete() { deletePassword.value = ''; deleteError.value = ''; deleteOpen.value = true; }
async function confirmDelete() {
  if (deleting.value) return;
  const revision = authState.revision;
  if (!deletePassword.value) { deleteError.value = '请输入登录密码以确认注销。'; return; }
  deleting.value = true; deleteError.value = '';
  try {
    await deleteAccount(deletePassword.value);
    if (!mounted || authState.revision !== revision + 1 || readAccessToken()) return;
    deleteOpen.value = false; hasSession.value = false;
    paneTrail.length = 0; pane.value = 'home';
    notify('账号已注销，账户与资料已删除');
  } catch (error) {
    if (mounted && revision === authState.revision) deleteError.value = error instanceof Error ? error.message : '注销失败，请稍后重试。';
  } finally {
    if (revision === authState.revision) { deleting.value = false; deletePassword.value = ''; }
  }
}
watch(pane, async () => {
  if (pane.value !== 'account') resetPasswordForm();
  await nextTick();
  root.value?.querySelector('h1')?.focus({ preventScroll: true });
});
onBeforeUnmount(() => { clearTimeout(noticeTimer); });
</script>

<template>
  <ElasticList :key="pane" class="more-page" aria-label="个人资料与设置内容"><div ref="root" class="more-content">
    <template v-if="pane === 'home'">
      <p v-if="sessionStatus === 'loading'" class="profile-status" role="status">正在加载个人资料…</p>
      <div v-else-if="sessionStatus === 'error'" class="profile-status">
        <p role="alert">{{ profileError }}</p>
        <button type="button" @click="loadProfile">重新加载资料</button>
      </div>
      <section v-else-if="sessionStatus === 'guest'" class="profile-header guest-header" aria-label="未登录">
        <span v-sketch class="guest-avatar sketch" aria-hidden="true"><OnboardingIcon name="person" /></span>
        <div class="profile-copy"><h1 tabindex="-1">还没有登录</h1><p class="profile-identity">登录后管理资料、兴趣和收藏</p></div>
        <button v-sketch class="guest-login sketch pencil-fill" data-pencil="yellow" type="button" @click="requestLogin('home')">登录/注册</button>
      </section>
      <section v-else class="profile-header" aria-label="个人资料">
        <ProfileAvatar :kind="profile.avatar" />
        <div class="profile-copy"><h1 tabindex="-1">{{ profile.nickname || '完善你的资料' }}</h1><p class="profile-identity">北京大学 · {{ identityLabel }}</p><p class="profile-bio">{{ profile.bio || '还没有填写简介，可在编辑资料中完善。' }}</p></div>
        <button class="edit-profile" type="button" aria-label="编辑个人资料" :disabled="!canEditProfile" @click="open('profile')"><MoreIcon name="edit" /></button>
      </section>
      <section v-sketch class="interest-card sketch sketch-white" aria-labelledby="home-interest-title">
        <header class="section-heading"><h2 id="home-interest-title">兴趣小档案</h2><button type="button" :disabled="sessionStatus === 'loading' || sessionStatus === 'error'" @click="open('interests')">调整 <MoreIcon name="chevron" /></button></header>
        <p v-if="sessionStatus === 'guest'" class="empty-interests">登录后设置兴趣，获得更合心意的推荐。</p>
        <template v-else>
          <div v-if="pickedInterests.length" class="interest-tags" :class="{ muted: !prefs.personalized }"><span v-for="item in pickedInterests" :key="item.id" v-sketch class="interest-tag sketch pencil-fill" :data-pencil="item.pencil"><OnboardingIcon :name="item.icon" />{{ item.label }}</span></div>
          <p v-else class="empty-interests">还没圈定兴趣？点击“调整”，找到喜欢的事。</p>
          <p class="card-footnote">{{ prefs.personalized ? '把喜欢的事，留一点位置。' : '个性化推荐已关闭，点击调整可重新开启。' }}</p>
        </template>
      </section>
      <button v-sketch class="favorites-entry sketch pencil-fill" data-pencil="yellow" type="button" @click="open('favorites')"><MoreIcon name="heart" /><span><strong>收藏列表</strong><small>{{ favoritesSummary }}</small></span><MoreIcon class="row-chevron" name="chevron" /></button>
      <RouterLink class="feedback-history-entry" to="/feedback">我的反馈 · 查看历史与处理进度 →</RouterLink>
      <section class="settings-menu" aria-label="个人设置">
        <button v-for="item in menuItems" :key="item.id" class="menu-row" type="button" @click="open(item.id)"><span v-sketch class="menu-icon sketch" :data-pencil="item.color"><MoreIcon :name="item.icon" /></span><span class="menu-copy"><strong>{{ item.label }}</strong><small>{{ item.note }}</small></span><MoreIcon class="row-chevron" name="chevron" /><svg class="row-divider" viewBox="0 0 360 6" preserveAspectRatio="none" aria-hidden="true"><path d="M4 3 Q85 2 174 3 T356 3" /></svg></button>
      </section>
    </template>
    <template v-else>
      <header class="pane-heading"><button type="button" class="back-button" aria-label="返回" :disabled="pane === 'profile' && profileSaving" @click="goBack"><MoreIcon name="back" /></button><h1 tabindex="-1">{{ titles[pane] }}</h1></header>
      <form v-if="pane === 'profile'" class="profile-form" @submit.prevent="saveProfile">
        <p class="pane-lede">让这张小名片，更像你一点。</p>
        <div class="avatar-options" role="group" aria-label="选择头像"><button v-for="item in avatarOptions" :key="item.id" type="button" :aria-label="`选择${item.label}头像`" :disabled="profileSaving" :aria-pressed="profileDraft.avatar === item.id" @click="profileDraft.avatar = item.id"><ProfileAvatar :kind="item.id" /><span>{{ item.label }}</span><MoreIcon v-if="profileDraft.avatar === item.id" name="check" /></button></div>
        <label class="form-field"><span>昵称</span><div v-sketch class="field-outline sketch"><input v-model="profileDraft.nickname" :disabled="profileSaving" maxlength="32" autocomplete="nickname" required aria-label="昵称" /></div></label>
        <p class="small-note">校园身份可在“兴趣小档案”中选填，不收集性别或院系。</p>
        <label class="form-field"><span>一句话介绍自己</span><div v-sketch class="field-outline sketch"><textarea v-model="profileDraft.bio" :disabled="profileSaving" rows="2" maxlength="200" aria-label="个人介绍" placeholder="最近想探索些什么？"></textarea></div></label>
        <button v-sketch class="primary-button sketch" data-pencil="yellow" type="submit" :disabled="profileSaving || !canEditProfile || !profileDraft.nickname.trim()">{{ profileSaving ? '正在保存…' : '保存资料' }} <MoreIcon name="check" /></button>
        <p v-if="profileSaveError" role="alert">{{ profileSaveError }}</p>
        <button type="button" :disabled="profileSaving" @click="goBack">取消</button>
      </form>
      <PersonalizationSettings v-else-if="pane === 'interests'" section="interests" @saved="interestsSaved" />
      <FavoritesList v-else-if="pane === 'favorites'" @remove="notify" />
      <PersonalizationSettings v-else-if="pane === 'permissions'" section="notifications" @saved="notify('通知偏好已保存')" />
      <section v-else-if="pane === 'account'" aria-label="账户与隐私设置">
        <h2 class="field-heading">账户信息</h2>
        <dl v-if="authState.user" class="account-info"><div><dt>账户 ID</dt><dd>{{ authState.user.id }}</dd></div><div><dt>登录邮箱</dt><dd>{{ authState.user.email }}</dd></div></dl>
        <div v-else-if="hasSession" class="profile-status" role="status"><p>{{ profileError || '正在恢复账户信息…' }}</p><button v-if="profileError" type="button" @click="loadProfile">重新读取账户信息</button></div>
        <p v-else class="guest-guide">登录后可查看账户信息、修改密码和注销账号。<button v-sketch class="guest-login sketch" data-pencil="yellow" type="button" @click="requestLogin('account')">登录/注册</button></p>
        <h2 class="field-heading spaced-heading">定位权限</h2>
        <div class="switch-row"><span><strong>使用定位发现附近活动</strong><small>开启后用于附近查询及智能助手；仍需系统授权</small></span><PreferenceSwitch :model-value="locationEnabled" label="使用定位发现附近活动" @update:model-value="setLocationEnabled" /></div>
        <p class="small-note" role="status">{{ locationStatus }}</p>
        <button v-if="locationEnabled && !['locating', 'located'].includes(locationTrackingState)" type="button" @click="restartLocationTracking">重试定位</button>
        <p class="small-note">当前校区：{{ browsingCampus.name }}</p>
        <h2 class="field-heading spaced-heading">推荐数据偏好</h2><p class="small-note">你来决定，推荐可以参考哪些信息。</p>
        <button type="button" @click="open('interests')">修改身份、兴趣和推荐使用偏好</button>
        <template v-if="authState.user">
        <h2 class="field-heading spaced-heading">修改密码</h2>
        <p class="small-note">修改成功后当前设备保持登录，其他设备上的登录会被撤销。</p>
        <button v-if="!passwordOpen" v-sketch class="secondary-button sketch" type="button" @click="openPassword">修改密码</button>
        <form v-else @submit.prevent="submitPassword">
          <label class="form-field"><span>当前密码</span><div v-sketch class="field-outline sketch"><input v-model="currentPassword" :disabled="changingPassword" type="password" autocomplete="current-password" aria-label="当前密码" placeholder="当前登录密码" /></div></label>
          <label class="form-field"><span>新密码</span><div v-sketch class="field-outline sketch"><input v-model="newPassword" :disabled="changingPassword" type="password" autocomplete="new-password" aria-label="新密码" placeholder="10–128 位，且不同于当前密码" /></div></label>
          <label class="form-field"><span>确认新密码</span><div v-sketch class="field-outline sketch"><input v-model="confirmPassword" :disabled="changingPassword" type="password" autocomplete="new-password" aria-label="确认新密码" placeholder="再次输入新密码" /></div></label>
          <p v-if="passwordError" class="small-note" role="alert">{{ passwordError }}</p>
          <button v-sketch class="secondary-button sketch" type="button" :disabled="changingPassword" @click="cancelPassword">取消</button>
          <button v-sketch class="primary-button sketch" data-pencil="yellow" type="submit" :disabled="changingPassword || !currentPassword || !newPassword || !confirmPassword">{{ changingPassword ? '正在修改…' : '保存新密码' }}</button>
        </form>
        <button v-sketch class="secondary-button sketch" type="button" @click="signOut"><MoreIcon name="logout" />退出登录</button>
        <h2 class="field-heading spaced-heading">注销账号</h2>
        <p class="small-note">注销会永久删除账户、个人资料、对话、收藏、反馈及其处理记录，无法恢复；退出登录只结束当前会话，不会删除账户。</p>
        <button v-if="!deleteOpen" v-sketch class="secondary-button sketch" type="button" :disabled="!authState.user" @click="openDelete">注销账号</button>
        <form v-else @submit.prevent="confirmDelete">
          <label class="form-field"><span>输入登录密码确认注销</span><div v-sketch class="field-outline sketch"><input v-model="deletePassword" type="password" autocomplete="current-password" aria-label="登录密码" placeholder="登录密码" /></div></label>
          <p v-if="deleteError" class="small-note" role="alert">{{ deleteError }}</p>
          <button v-sketch class="secondary-button sketch" type="button" :disabled="deleting" @click="deleteOpen = false">取消</button>
          <button v-sketch class="primary-button sketch" data-pencil="pink" type="submit" :disabled="deleting || !deletePassword">{{ deleting ? '正在注销…' : '确认注销' }}</button>
        </form>
        </template>
      </section>
      <section v-else-if="pane === 'appearance'" aria-label="界面风格选择">
        <p class="pane-lede">用喜欢的颜色，打开校园生活。</p>
        <div v-sketch class="style-preview sketch" data-pencil="yellow"><div v-sketch class="mini-ui sketch" aria-hidden="true"><div v-sketch class="mini-header sketch" data-pencil="blue"></div><div class="mini-tags"><i v-sketch class="sketch" data-pencil="mint"></i><i v-sketch class="sketch" data-pencil="pink"></i></div><div v-sketch class="mini-nav sketch" data-pencil="yellow"></div></div><div><h2>彩铅手绘</h2><p>黑铅勾线 · 彩铅平涂 · 小赖字体</p><span class="current-style"><MoreIcon name="check" />正在使用</span></div></div>
        <button v-sketch class="future-style sketch" type="button" disabled><MoreIcon name="palette" /><span>更多界面风格<small>正在准备中</small></span></button>
      </section>
      <section v-else-if="pane === 'help'" aria-label="帮助与反馈">
        <h2 class="field-heading">一点小帮助</h2>
        <details class="help-question"><summary>想换一换推荐的活动？</summary><p>从兴趣小档案调整标签，也可以在兴趣小档案的最后选择“多些新发现”。</p></details>
        <details class="help-question"><summary>在哪里看近期活动？</summary><p>活动日历按日期整理校园活动；活动地图可以查看地点、建筑与楼层。</p></details>
        <div class="help-links"><button v-sketch class="sketch" data-pencil="blue" type="button" @click="router.push('/calendar')">去看活动日历</button><button v-sketch class="sketch" data-pencil="mint" type="button" @click="router.push('/agent')">和 LiLi 聊聊</button></div>
        <HelloConnectionTest v-if="showInternalTools" />
        <h2 class="field-heading spaced-heading">想对我们说</h2>
        <RouterLink class="feedback-history-entry" to="/feedback">查看我的反馈 →</RouterLink>
        <FeedbackForm />
        <p class="home-note">LiveLife<span>发现校园生活的每一种颜色。<br />界面预览 · v0.1</span></p>
      </section>
    </template>
    <Teleport to=".phone-shell" defer><Transition name="more-toast"><p v-if="notice" v-sketch class="more-notice sketch" data-pencil="yellow" role="status">{{ notice }}</p></Transition></Teleport>
  </div></ElasticList>
</template>

<style scoped>
.feedback-history-entry { display: block; padding: 14px 12px; min-height: 44px; box-sizing: border-box; color: var(--ink); line-height: 1.6; }
.more-page { flex: 1; min-height: 0; width: 100%; }
.more-content { padding: 8px 17px 18px; }
.profile-status { margin: 8px 2px 14px; color: var(--muted); font-size: 13px; line-height: 1.6; }
.profile-status p { margin: 0 0 6px; }
.profile-status button { min-height: 44px; padding: 6px 0; border: 0; background: transparent; color: var(--ink); text-decoration: underline; }
.edit-profile:disabled, .section-heading button:disabled { opacity: .45; cursor: default; }
.interest-tags.muted { opacity: .5; }
.profile-header { position: relative; display: flex; align-items: center; gap: 13px; margin: 2px 0 21px; padding: 7px 3px; min-height: 106px; }
.guest-header { min-height: 96px; }
.guest-avatar { display: grid; place-items: center; width: 74px; height: 74px; flex: none; background: transparent; color: var(--muted); }
.guest-avatar :deep(.ob-icon) { width: 34px; height: 34px; }
.guest-login { flex: none; min-height: 44px; padding: 10px 16px; border: 0; background: transparent; font-size: 14px; }
.guest-guide { margin: 8px 3px 0; font-size: 13px; line-height: 1.9; color: var(--muted); }
.guest-guide .guest-login { display: block; margin-top: 10px; }
.profile-copy { flex: 1; min-width: 0; padding-right: 23px; }.profile-copy h1 { margin: 0 0 9px; font-size: 24px; line-height: 1.35; letter-spacing: 0; overflow-wrap: anywhere; -webkit-text-stroke: 0; }
.profile-identity { margin: 0; font-size: 12px; color: var(--muted); }.profile-bio { margin: 9px 0 0; font-size: 12px; line-height: 1.7; overflow-wrap: anywhere; }
.edit-profile { position: absolute; right: -3px; top: 1px; display: grid; place-items: center; width: 44px; height: 44px; padding: 11px; border: 0; background: transparent; }.edit-profile .more-icon { width: 21px; height: 21px; }
.interest-card { padding: 12px 15px 13px; margin-bottom: 13px; background: transparent; }
.section-heading { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 4px; }h2 { font-size: 16px; font-weight: 400; }.section-heading h2 { margin: 0; }.section-heading button { display: flex; align-items: center; gap: 2px; min-height: 36px; padding: 7px 0 7px 10px; background: transparent; border: 0; font-size: 12px; color: var(--muted); }.section-heading .more-icon { width: 14px; height: 14px; }
.interest-tags { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 7px 9px; }.interest-tag { display: flex; align-items: center; justify-content: center; gap: 7px; min-height: 35px; padding: 7px; font-size: 12px; background: transparent; }.interest-tag .ob-icon { width: 17px; height: 17px; }.card-footnote { margin: 10px 2px 0; font-size: 11px; color: var(--muted); }.empty-interests { margin: 12px 0; font-size: 13px; line-height: 1.7; color: var(--muted); }
.favorites-entry { display: flex; align-items: center; gap: 11px; width: 100%; min-height: 78px; padding: 14px 17px; margin: 0 0 16px; background: transparent; text-align: left; }.favorites-entry>span { min-width: 0; flex: 1; }.favorites-entry strong,.menu-copy strong { display: block; font-size: 15px; font-weight: 400; }.favorites-entry small { display: block; margin-top: 6px; font-size: 11px; line-height: 1.6; }.row-chevron { margin-left: auto; width: 17px; height: 17px; flex: none; color: var(--muted); }
.settings-menu { padding: 0 4px; }.menu-row { position: relative; display: flex; align-items: center; gap: 11px; width: 100%; min-height: 65px; padding: 10px 6px; background: transparent; border: 0; text-align: left; }.menu-icon { display: grid; place-items: center; width: 39px; height: 39px; flex: none; }.menu-icon .more-icon { width: 23px; height: 23px; }.menu-copy { flex: 1; min-width: 0; }.menu-copy small { display: block; margin-top: 5px; font-size: 11px; color: var(--muted); line-height: 1.4; }.row-divider { position: absolute; bottom: -1px; left: 51px; width: calc(100% - 51px); height: 5px; fill: none; stroke: var(--ink); stroke-opacity: .22; stroke-width: .9; stroke-linecap: round; }.menu-row:last-child .row-divider { display: none; }
.home-note { margin: 24px 0 5px; text-align: center; font-size: 12px; line-height: 1.7; color: var(--muted); }.home-note span { display: block; margin-top: 5px; font-size: 10px; }
.pane-heading { display: flex; align-items: center; gap: 7px; margin: 0 0 18px; min-height: 44px; }.pane-heading .back-button { display: grid; place-items: center; width: 42px; height: 44px; margin-left: -6px; padding: 9px; background: transparent; border: 0; }.pane-heading h1 { font-size: 23px; font-weight: 400; -webkit-text-stroke: 0; }.pane-lede { margin: 3px 2px 23px; color: var(--muted); font-size: 14px; line-height: 1.9; }
.form-field { display: block; margin: 0 0 18px; }.form-field>span { display: block; margin: 0 4px 7px; font-size: 13px; }.field-outline { padding: 10px 13px; background: transparent; }.field-outline input,.field-outline select,.field-outline textarea { display: block; width: 100%; min-height: 28px; padding: 3px 0; margin: 0; font: inherit; font-size: 16px; line-height: 1.7; border: 0; color: var(--ink); background: transparent; outline: none; }.field-outline select { padding-right: 4px; }.field-outline textarea { resize: vertical; max-height: 180px; }.field-outline:focus-within { outline: 2px solid #456e9977; outline-offset: -2px; border-radius: 14px; }.field-outline input::placeholder,.field-outline textarea::placeholder { color: var(--muted); }.form-two-columns { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 12px; }
.avatar-options { display: flex; justify-content: space-around; gap: 8px; margin: 3px 0 25px; }.avatar-options button { position: relative; display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 4px; background: transparent; border: 0; font-size: 12px; }.avatar-options .more-icon { position: absolute; right: 0; top: 58px; width: 23px; height: 23px; stroke-width: 2.5; }.avatar-options :deep(.profile-avatar) { width: 74px; height: 74px; }.avatar-options :deep(.profile-avatar .avatar-art) { width: 65px; height: 65px; }
.primary-button,.secondary-button { display: flex; align-items: center; justify-content: center; gap: 10px; min-height: 52px; width: 100%; padding: 12px; margin-top: 23px; font-size: 16px; background: transparent; }.primary-button .more-icon,.secondary-button .more-icon { width: 20px; height: 20px; }.primary-button:disabled,button:disabled { opacity: .5; cursor: default; }
.switch-row { display: flex; align-items: center; justify-content: space-between; gap: 16px; min-height: 81px; padding: 13px 3px; border-bottom: 1px solid #20304b16; }.switch-row>span { min-width: 0; flex: 1; }.switch-row strong { display: block; font-size: 14px; line-height: 1.6; font-weight: 400; }.switch-row small { display: block; margin-top: 6px; font-size: 12px; line-height: 1.7; color: var(--muted); }.field-heading { margin: 16px 3px 9px; font-size: 15px; }.spaced-heading { margin-top: 29px; }.time-choices { display: flex; gap: 8px; margin-top: 14px; }.time-choices button { flex: 1; padding: 12px 5px; min-height: 44px; background: transparent; font-size: 13px; }.small-note { margin: 12px 4px; color: var(--muted); font-size: 12px; line-height: 1.9; }.preview-note { margin: 22px 4px; font-size: 11px; line-height: 1.8; color: var(--muted); }
.account-info { margin: 4px 3px; font-size: 14px; }.account-info>div { display: flex; gap: 15px; justify-content: space-between; padding: 17px 0; border-bottom: 1px solid #20304b16; }.account-info dt { color: var(--muted); font-size: 13px; }.account-info dd { margin: 0; overflow-wrap: anywhere; text-align: right; }.plain-setting { display: flex; align-items: center; justify-content: space-between; width: 100%; padding: 17px 3px; border: 0; border-bottom: 1px solid #20304b16; background: transparent; font-size: 14px; text-align: left; }.plain-setting>span:last-child { display: flex; align-items: center; gap: 4px; font-size: 12px; color: var(--muted); }.plain-setting small { display: block; margin-top: 7px; color: var(--muted); font-size: 11px; }.plain-setting .more-icon { width: 15px; height: 15px; }
.style-preview { padding: 22px 20px; background: transparent; }.style-preview h2 { margin: 20px 0 9px; font-size: 20px; }.style-preview p { margin: 0; font-size: 12px; line-height: 1.8; }.current-style { display: inline-flex; align-items: center; gap: 5px; margin-top: 14px; font-size: 12px; }.current-style .more-icon { width: 16px; height: 16px; }.mini-ui { width: 118px; margin: 0 auto; padding: 12px 9px 7px; background: transparent; }.mini-header { height: 23px; }.mini-tags { display: flex; gap: 4px; margin: 10px 0; }.mini-tags i { display: block; flex: 1; height: 32px; }.mini-nav { height: 20px; }.future-style { display: flex; align-items: center; gap: 12px; width: 100%; min-height: 82px; margin-top: 16px; padding: 17px; text-align: left; background: transparent; }.future-style span { font-size: 14px; }.future-style small { display: block; font-size: 11px; margin-top: 8px; }
.help-question { padding: 17px 4px; border-bottom: 1px solid #20304b22; font-size: 14px; }.help-question summary { cursor: pointer; line-height: 1.7; }.help-question p { margin: 12px 0 0; font-size: 13px; color: var(--muted); line-height: 1.9; }.help-links { display: flex; gap: 9px; margin-top: 18px; }.help-links button { flex: 1; padding: 12px 8px; background: transparent; font-size: 13px; min-height: 46px; }
.more-notice { position: absolute; z-index: 75; bottom: calc(105px + var(--safe-bottom)); left: 50%; transform: translateX(-50%); width: max-content; max-width: calc(100% - 40px); margin: 0; padding: 13px 18px; font-size: 13px; text-align: center; background: transparent; backdrop-filter: blur(10px); }.more-toast-enter-active,.more-toast-leave-active { transition: opacity .2s ease; }.more-toast-enter-from,.more-toast-leave-to { opacity: 0; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0,0,0,0); white-space: nowrap; }
@media(max-width:359px) { .profile-header { gap: 10px; padding-inline: 0; }.profile-header :deep(.profile-avatar) { width: 69px; height: 73px; }.profile-header :deep(.profile-avatar .avatar-art) { width: 64px; height: 64px; }.profile-copy h1 { font-size: 21px; }.profile-bio { font-size: 11px; }.interest-card { padding-inline: 12px; }.interest-tag { gap: 5px; font-size: 11px; }.favorites-entry { padding-inline: 14px; gap: 9px; }.favorites-entry small { font-size: 10px; }.avatar-options { gap: 4px; }.avatar-options :deep(.profile-avatar) { width: 66px; height: 68px; }.avatar-options :deep(.profile-avatar .avatar-art) { width: 60px; height: 60px; } }
@media(prefers-reduced-motion:reduce) { .more-toast-enter-active,.more-toast-leave-active { transition: none; } }
</style>
