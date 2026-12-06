<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { AuthRateLimitError, login as loginAccount, register as registerAccount, resetPassword, sendEmailCode, sendPasswordResetCode } from '../../api/auth';
import AppIcon from '../../components/AppIcon.vue';
import BalloonArt from './BalloonArt.vue';
import OnboardingIcon from './OnboardingIcon.vue';

const emit = defineEmits(['login']);
const mode = defineModel('mode', { type: String, default: 'login' });
const modes = [
  { id: 'login', label: '登录' },
  { id: 'register', label: '注册' },
];
const email = ref('');
const verificationCode = ref('');
const password = ref('');
const confirmPassword = ref('');
const remember = ref(true);
const showPassword = ref(false);
const showConfirm = ref(false);
const busy = ref(false);
const sendingCode = ref(false);
const error = ref('');
const notice = ref('');
const codeCooldown = ref(0);
const loginCooldown = ref(0);
let loginTimer;
function coolLogin(seconds) {
  clearInterval(loginTimer);
  const until = Date.now() + seconds * 1000;
  loginCooldown.value = seconds;
  loginTimer = setInterval(() => {
    loginCooldown.value = Math.max(0, Math.ceil((until - Date.now()) / 1000));
    if (!loginCooldown.value) clearInterval(loginTimer);
  }, 250);
}
const needsCode = computed(() => mode.value !== 'login');
const isReset = computed(() => mode.value === 'reset');
let cooldownTimer;
let generation = 0;
onBeforeUnmount(() => { generation++; clearInterval(cooldownTimer); clearInterval(loginTimer); });
watch(mode, () => {
  generation++; password.value = ''; confirmPassword.value = ''; verificationCode.value = '';
  showPassword.value = false; showConfirm.value = false;
  clearInterval(cooldownTimer); codeCooldown.value = 0;
}, { flush: 'sync' });

async function requestCode() {
  if (busy.value || sendingCode.value || codeCooldown.value || !email.value.trim()) return;
  const current = generation;
  sendingCode.value = true; error.value = ''; notice.value = '';
  try {
    if (isReset.value) {
      await sendPasswordResetCode(email.value.trim());
      if (current !== generation) return;
      notice.value = '如果该邮箱已注册，重置验证码已发送，请查收邮件。';
    } else {
      await sendEmailCode(email.value.trim());
      if (current !== generation) return;
      notice.value = '如果该邮箱可注册，验证码已发送，请查收邮件。';
    }
    codeCooldown.value = 60;
    cooldownTimer = setInterval(() => {
      codeCooldown.value -= 1;
      if (codeCooldown.value <= 0) clearInterval(cooldownTimer);
    }, 1000);
  } catch (cause) {
    if (current === generation) error.value = cause instanceof Error ? cause.message : '验证码发送失败，请稍后重试。';
  } finally { sendingCode.value = false; }
}

async function submit() {
  if (busy.value || sendingCode.value || (mode.value === 'login' && loginCooldown.value)) return;
  const current = generation;
  error.value = ''; notice.value = '';
  if (needsCode.value && password.value !== confirmPassword.value) {
    error.value = '两次输入的密码不一致'; return;
  }
  busy.value = true;
  try {
    if (mode.value === 'login') {
      await loginAccount(email.value.trim(), password.value, remember.value);
    } else if (mode.value === 'reset') {
      await resetPassword(email.value.trim(), verificationCode.value.trim(), password.value);
      if (current !== generation) return;
      password.value = ''; confirmPassword.value = ''; verificationCode.value = '';
      mode.value = 'login';
      notice.value = '密码已重置，请使用新密码登录。';
      return;
    } else {
      await registerAccount(email.value.trim(), verificationCode.value.trim(), password.value);
    }
    if (current !== generation) return;
    password.value = ''; confirmPassword.value = ''; verificationCode.value = '';
    emit('login', { registered: mode.value === 'register' });
  } catch (cause) {
    if (current === generation) {
      if (mode.value === 'login' && cause instanceof AuthRateLimitError) {
        coolLogin(cause.retryAfter); error.value = '登录尝试过于频繁，请等待倒计时结束后重试。';
      } else error.value = cause instanceof Error ? cause.message : '操作失败，请稍后重试。';
    }
  } finally { busy.value = false; }
}
</script>

<template>
  <form class="account" @submit.prevent="submit">
    <BalloonArt class="hero" />
    <div class="hero-title">
      <AppIcon class="title-spark" name="spark" />
      <h1 id="onboarding-title" tabindex="-1">欢迎来到 LiveLife</h1>
      <AppIcon class="title-spark is-right" name="spark" />
      <svg class="title-underline" viewBox="0 0 140 16" aria-hidden="true"><path d="M6 10c16-6 30 4 46-2s28 4 42-3 28 3 40-4" /></svg>
    </div>

    <div v-sketch class="mode-switch sketch sketch-white sketch-cast" role="tablist" aria-label="登录或注册">
      <button
        v-for="item in modes"
        :key="`${item.id}-${mode === item.id}`"
        v-sketch
        class="mode-tab"
        :class="mode === item.id ? 'sketch pencil-fill' : ''"
        :data-pencil="mode === item.id ? 'blue' : undefined"
        type="button"
        :disabled="busy || sendingCode"
        role="tab"
        :aria-selected="mode === item.id"
        @click="mode = item.id"
      >{{ item.label }}</button>
    </div>

    <p class="form-message">使用 @pku.edu.cn 或 @stu.pku.edu.cn 校园邮箱。</p>

    <div class="field">
      <div class="field-head">
        <label for="account-email">校园邮箱</label>
        <span v-if="mode !== 'login'" class="required">必填</span>
      </div>
      <span v-sketch class="control sketch sketch-white">
        <OnboardingIcon name="person" />
        <span class="rule" aria-hidden="true"></span>
        <input :disabled="busy || sendingCode" id="account-email" v-model="email" type="email" name="email" autocomplete="email" maxlength="254" placeholder="name@pku.edu.cn 或 name@stu.pku.edu.cn" required>
      </span>
    </div>

    <div v-if="needsCode" class="field">
      <div class="field-head"><label for="account-code">邮箱验证码</label><span class="required">10 分钟有效</span></div>
      <span v-sketch class="control sketch sketch-white">
        <OnboardingIcon name="lock" /><span class="rule" aria-hidden="true"></span>
        <input :disabled="busy || sendingCode" id="account-code" v-model="verificationCode" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]{6}" placeholder="6 位验证码" required>
        <button class="code-button" type="button" :disabled="busy || sendingCode || codeCooldown > 0 || !email.trim()" @click="requestCode">{{ sendingCode ? '发送中…' : codeCooldown ? `${codeCooldown}s 后重发` : '获取验证码' }}</button>
      </span>
    </div>

    <div class="field">
      <div class="field-head">
        <label for="account-password">密码</label>
        <span v-if="mode !== 'login'" class="required">必填</span>
      </div>
      <span v-sketch class="control sketch sketch-white">
        <OnboardingIcon name="lock" />
        <span class="rule" aria-hidden="true"></span>
        <input :disabled="busy || sendingCode" id="account-password" v-model="password" :type="showPassword ? 'text' : 'password'" name="password" :autocomplete="mode === 'login' ? 'current-password' : 'new-password'" :minlength="mode !== 'login' ? 10 : undefined" maxlength="128" :placeholder="mode !== 'login' ? '至少 10 位' : '请输入密码'" required>
        <button class="peek" type="button" :aria-pressed="showPassword" :aria-label="showPassword ? '隐藏密码' : '显示密码'" @click="showPassword = !showPassword">
          <OnboardingIcon :name="showPassword ? 'eye-off' : 'eye'" />
        </button>
      </span>
    </div>

    <div v-if="needsCode" class="field">
      <div class="field-head">
        <label for="account-confirm">确认密码</label>
        <span class="required">必填</span>
      </div>
      <span v-sketch class="control sketch sketch-white">
        <OnboardingIcon name="lock" />
        <span class="rule" aria-hidden="true"></span>
        <input :disabled="busy || sendingCode" id="account-confirm" v-model="confirmPassword" :type="showConfirm ? 'text' : 'password'" name="confirm-password" autocomplete="new-password" minlength="10" maxlength="128" placeholder="请再次输入密码" required>
        <button class="peek" type="button" :aria-pressed="showConfirm" :aria-label="showConfirm ? '隐藏确认密码' : '显示确认密码'" @click="showConfirm = !showConfirm">
          <OnboardingIcon :name="showConfirm ? 'eye-off' : 'eye'" />
        </button>
      </span>
    </div>

    <label v-if="mode === 'login'" class="remember">
      <input v-model="remember" type="checkbox">
      记住登录状态
    </label>

    <button v-if="mode === 'login'" class="forgot" type="button" :disabled="busy || sendingCode" @click="mode = 'reset'; error = ''; notice = ''">忘记密码？</button>
    <button v-else-if="isReset" class="forgot" type="button" :disabled="busy || sendingCode" @click="mode = 'login'; error = ''; notice = ''">返回登录</button>



    <p v-if="error" class="form-message error" role="alert">{{ error }}</p>
    <p v-if="notice" class="form-message" role="status">{{ notice }}</p>
    <p v-if="mode === 'login' && loginCooldown" class="form-message" role="status">{{ loginCooldown }} 秒后可重试；也可以使用忘记密码。</p>
    <button v-sketch class="enter sketch pencil-fill" data-pencil="yellow" type="submit" :disabled="busy || sendingCode || (mode === 'login' && loginCooldown > 0)">
      {{ busy ? '请稍候…' : mode === 'login' ? '登录并进入' : isReset ? '重置密码' : '验证邮箱并注册' }} <AppIcon class="forward" name="chevron" />
    </button>
  </form>
</template>

<style scoped>
.account { display: flex; flex-direction: column; width: 100%; padding: 0 0 6px; }
.hero { width: 56px; height: 56px; margin: 0 auto 2px; }
.hero-title { position: relative; display: flex; align-items: center; justify-content: center; gap: 8px; margin-bottom: 8px; }
.hero-title h1 { font-size: 22px; margin: 0; line-height: 1.4; text-align: center; }
.title-spark { width: 16px; height: 16px; color: #f2c431; }
.is-right { transform: rotate(18deg); }
.title-spark:not(.is-right) { transform: rotate(-16deg); }
.title-underline { position: absolute; left: 54%; bottom: -4px; width: 128px; height: 14px; fill: none; stroke: #ffdf32; stroke-width: 3.2; stroke-linecap: round; }
.mode-switch { display: grid; grid-template-columns: 1fr 1fr; width: min(248px, 74%); margin: 0 auto 8px; padding: 2px; background: transparent; }
.mode-tab { min-height: 44px; border: 0; background: transparent; font-size: 16px; color: var(--ink); }
.mode-tab:disabled { opacity: .55; }
.field { margin-bottom: 6px; }
.field-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; margin: 0 2px 3px; font-size: 14px; line-height: 1.4; }
.required { color: #a3adbd; font-size: 13px; }
.code-button { flex: none; min-height: 44px; padding: 4px 7px; border: 0; background: transparent; color: #456e99; font: inherit; font-size: 13px; }
.code-button:disabled, .enter:disabled { opacity: .55; }
.form-message { margin: 0 0 8px; color: #456e99; font-size: 13px; line-height: 1.5; }
.forgot { align-self: flex-end; min-height: 44px; padding: 0 2px; border: 0; background: transparent; color: #456e99; font: inherit; font-size: 13px; }
.form-message.error { color: #ad3e35; }
.control { display: flex; align-items: center; gap: 8px; width: 100%; min-height: 44px; padding: 0 6px 0 14px; background: transparent; color: var(--ink); }
.rule { width: 1px; align-self: stretch; margin: 14px 2px; background: #c5ceda; }
.control input { flex: 1; min-width: 0; min-height: 44px; border: 0; background: transparent; font: inherit; font-size: 16px; color: var(--ink); padding: 0; }
.control input::placeholder { color: #9aa6b8; }
.control input:focus, .control input:focus-visible { outline: none; }
.peek { width: 44px; height: 44px; border: 0; background: transparent; color: var(--ink); display: grid; place-items: center; padding: 0; flex: none; }
.remember { display: flex; align-items: center; min-height: 44px; margin: 0 0 6px; }
.remember { gap: 8px; width: fit-content; font-size: 15px; }
.remember input { appearance: none; width: 18px; height: 18px; margin: 0; border: 1.6px solid var(--ink); border-radius: 4px; background: #fff; display: grid; place-items: center; flex: none; }
.remember input:checked { background: var(--ink); }
.remember input:checked::after { content: ''; width: 8px; height: 4px; border-left: 2px solid #fff; border-bottom: 2px solid #fff; transform: translateY(-1px) rotate(-45deg); }
.remember input:focus-visible { outline: 3px solid #456e99; outline-offset: 3px; }
.enter { width: 100%; min-height: 44px; border: 0; background: transparent; font-size: 18px; display: flex; align-items: center; justify-content: center; gap: 8px; }
.forward { width: 18px; height: 18px; transform: rotate(-90deg); }
@media (max-width: 359px) {
  .hero-title h1 { font-size: 21px; }
  .title-underline { width: 108px; left: 52%; }
  .mode-tab, .enter { font-size: 16px; }
}
</style>
