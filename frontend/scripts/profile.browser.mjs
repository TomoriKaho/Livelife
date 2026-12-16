// Run from an isolated, fully mounted Vite calendar tab; no real account is used.
import router from '../src/router/index.ts';
import { authState, deleteAccount, restoreSession, writeAuthToken } from '../src/api/auth.ts';
import { fetchProfile, updateProfile } from '../src/api/profile.ts';
import { androidState } from '../src/platform/android-config.ts';
import { previewState } from '../src/platform/runtime-config.ts';

const assert = (value, message) => { if (!value) throw new Error(message); };
const waitFor = async condition => {
  const deadline = performance.now() + 5000;
  while (!condition()) {
    if (performance.now() > deadline) throw new Error('Profile regression timed out');
    await new Promise(resolve => requestAnimationFrame(resolve));
  }
};

async function withProfileFixture(check) {
  const originalFetch = window.fetch, originalRoute = router.currentRoute.value.fullPath;
  const key = 'livelife.auth.token', local = localStorage.getItem(key), session = sessionStorage.getItem(key);
  const user = authState.user;
  const preview = { ...previewState }, android = androidState.config;
  const fixture = { profile: { display_name: '回归测试用户', bio: '', interests: [], avatar_id: 'student' }, deleteStatus: 400, deleteNetworkError: false,
    sha: 'a'.repeat(40), profileRequests: 0, profilePatches: [], profileStatus: 200, profileNetworkError: false,
    profileReadGate: null, releaseProfileRead: null, status: null, statusOffline: false,
    passwordStatus: 204, passwordRequests: 0, passwordResponses: 0, passwordGate: null, releasePassword: null, passwordNetworkError: false,
    authStatus: 200, authGate: null, releaseAuth: null, authRequests: 0 };
  try {
    await router.push('/calendar');
    previewState.enabled = false; androidState.config = null;
    localStorage.setItem(key, 'profile-test-only'); sessionStorage.removeItem(key);
    authState.user = { id: crypto.randomUUID(), email: 'test@pku.edu.cn' };
    window.fetch = async (url, init) => {
      const path = new URL(url instanceof Request ? url.url : String(url), location.href).pathname;
      if (path.endsWith('/status.json')) {
        if (fixture.statusOffline) throw new TypeError('Test status unavailable');
        return Response.json(fixture.status);
      }
      if (path.endsWith('/auth/password')) {
        fixture.passwordRequests++;
        await fixture.passwordGate;
        fixture.passwordResponses++;
        if (fixture.passwordNetworkError) throw new TypeError('Test password connection unavailable');
        return fixture.passwordStatus === 204 ? new Response(null, { status: 204 })
          : Response.json({ detail: 'Test password failure' }, { status: fixture.passwordStatus });
      }
      if (path.endsWith('/auth/me') && init?.method === 'DELETE') {
        if (fixture.deleteNetworkError) throw new TypeError('Test network failure');
        return fixture.deleteStatus === 204 ? new Response(null, { status: 204 })
          : Response.json({ detail: 'Password is incorrect' }, { status: fixture.deleteStatus });
      }
      if (path.endsWith('/auth/me')) {
        const user = { ...(authState.user || { id: '00000000-0000-4000-8000-000000000120', email: 'test@pku.edu.cn' }) };
        const status = fixture.authStatus; fixture.authRequests++;
        await fixture.authGate; return Response.json(user, { status });
      }
      if (path.endsWith('/preferences/me')) {
        if (init?.method === 'PATCH') {
          if (fixture.profileStatus === 401) return Response.json({}, { status: 401 });
          const patch = JSON.parse(init.body);
          if (patch.interests) { fixture.profile.interests = patch.interests; fixture.profilePatches.push({interests:patch.interests}); }
        }
        return Response.json({ identity:'unspecified',personalized:true,direction:'interest',use_identity:true,use_interests:true,reminders:false,recommendations:false,advance_minutes:30,quiet:false,onboarding_completed:true });
      }
      if (path.endsWith('/profile/interests')) return Response.json([{tag:'music',label:'音乐'}]);
      if (path.endsWith('/profile/me')) {
        fixture.profileRequests++;
        const snapshot = structuredClone(fixture.profile);
        if (init?.method !== 'PATCH') await fixture.profileReadGate;
        if (fixture.profileNetworkError) throw new TypeError('Test profile unavailable');
        if (fixture.profileStatus !== 200) return Response.json({ detail: 'Test profile failure' }, { status: fixture.profileStatus });
        if (init?.method === 'PATCH') {
          const patch = JSON.parse(init.body);
          fixture.profilePatches.push(patch);
          Object.assign(fixture.profile, patch);
        }
        return Response.json(init?.method === 'PATCH' ? fixture.profile : snapshot, { headers: fixture.sha === null ? {} : { 'X-Livelife-Backend-SHA': fixture.sha } });
      }
      return originalFetch(url, init);
    };
    return await check(fixture);
  } finally {
    fixture.releaseProfileRead?.();
    fixture.releasePassword?.();
    fixture.releaseAuth?.();
    await router.push('/calendar'); window.fetch = originalFetch; authState.user = user;
    if (local === null) localStorage.removeItem(key); else localStorage.setItem(key, local);
    if (session === null) sessionStorage.removeItem(key); else sessionStorage.setItem(key, session);
    Object.assign(previewState, preview); androidState.config = android;
    await router.push(originalRoute);
  }
}

export async function verifyPasswordSession() {
  return withProfileFixture(async fixture => {
    const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
    const input = label => document.querySelector(`#app input[aria-label="${label}"]`);
    const button = text => [...document.querySelectorAll('#app button')].find(b => b.textContent.trim() === text);
    const fill = suffix => {
      for (const [label, value] of [['当前密码', `test-current-${suffix}`], ['新密码', `test-new-password-${suffix}`], ['确认新密码', `test-new-password-${suffix}`]]) {
        input(label).value = value; input(label).dispatchEvent(new Event('input', { bubbles: true }));
      }
    };
    const identity = suffix => {
      writeAuthToken(`password-test-${suffix}`);
      authState.user = { id: crypto.randomUUID(), email: `test-${suffix}@pku.edu.cn` };
    };
    await router.push('/more');
    await waitFor(() => document.querySelector('#app .menu-row'));
    [...document.querySelectorAll('#app .menu-row')].find(b => b.textContent.includes('账户与隐私')).click();
    await waitFor(() => button('修改密码')); button('修改密码').click();
    await waitFor(() => input('当前密码')); fill('A');
    writeAuthToken(null);
    await waitFor(() => !input('当前密码'));
    assert(!button('修改密码') && document.querySelector('#app .guest-guide'), 'Logout left password controls available');
    identity('B'); await waitFor(() => button('修改密码')); button('修改密码').click();
    await waitFor(() => input('当前密码')); fill('B'); await frame();
    fixture.passwordGate = new Promise(resolve => { fixture.releasePassword = resolve; });
    button('保存新密码').click();
    await waitFor(() => fixture.passwordRequests === 1);
    identity('C'); await frame(); button('修改密码').click();
    await waitFor(() => input('当前密码')); fill('C');
    fixture.releasePassword(); await waitFor(() => fixture.passwordResponses === 1); await frame();
    assert(input('当前密码')?.value === 'test-current-C', 'Old password success cleared a new identity form');
    assert(!document.querySelector('#app .more-notice')?.textContent.includes('密码已修改'), 'Old identity produced a success notice');
    fixture.passwordStatus = 401; fixture.passwordGate = null;
    await frame(); button('保存新密码').click();
    await waitFor(() => !input('当前密码'));
    assert(authState.user === null && !button('修改密码') && document.querySelector('#app .guest-guide'), '401 retained sensitive form controls');
    assert(document.querySelector('#app .more-notice')?.textContent.includes('重新登录'), '401 did not explain how to recover');
    return ['logout and account switch clear passwords; stale success cannot affect a new form; 401 closes the form'];
  });
}

export async function verifyPasswordForm() {
  return withProfileFixture(async fixture => {
    const key = 'livelife.auth.token';
    const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
    const field = label => document.querySelector(`#app input[aria-label="${label}"]`);
    const button = text => [...document.querySelectorAll('#app button')].find(b => b.textContent.trim() === text);
    const fill = (label, value) => { field(label).value = value; field(label).dispatchEvent(new Event('input', { bubbles: true })); };
    const open = async () => { button('修改密码').click(); await waitFor(() => field('当前密码')); };
    const submit = () => field('当前密码').closest('form').requestSubmit();
    const error = text => [...document.querySelectorAll('#app [role="alert"]')].some(el => el.textContent.includes(text));
    await router.push('/more'); await waitFor(() => document.querySelector('#app .menu-row'));
    [...document.querySelectorAll('#app .menu-row')].find(b => b.textContent.includes('账户与隐私')).click();
    await waitFor(() => button('修改密码')); await open();
    fill('当前密码', 'test-current-password');
    for (const [password, confirm, message] of [
      ['p@7', 'p@7', '10–128'], ['x'.repeat(129), 'x'.repeat(129), '10–128'],
      ['test-new-password', 'different-password', '不一致'],
      ['test-current-password', 'test-current-password', '不能与当前密码相同'],
    ]) {
      fill('新密码', password); fill('确认新密码', confirm); submit();
      await waitFor(() => error(message)); assert(fixture.passwordRequests === 0, 'Invalid password escaped client validation');
    }
    fill('新密码', 'test-new-password'); fill('确认新密码', 'test-new-password');
    for (const [status, network, message] of [[400, false, '当前密码错误'], [422, false, '10–128'], [503, false, '账号服务暂不可用'], [400, true, '无法连接后端']]) {
      fixture.passwordStatus = status; fixture.passwordNetworkError = network; submit();
      await waitFor(() => error(message) && button('保存新密码')?.disabled === false);
      assert(field('当前密码').value === 'test-current-password' && localStorage.getItem(key) === 'profile-test-only', 'Recoverable failure cleared the form or session');
    }
    fixture.passwordNetworkError = false; fixture.passwordStatus = 204;
    fixture.passwordGate = new Promise(resolve => { fixture.releasePassword = resolve; });
    const before = fixture.passwordRequests; submit(); submit();
    await waitFor(() => fixture.passwordRequests === before + 1); await frame();
    assert(['当前密码', '新密码', '确认新密码'].every(label => field(label).disabled), 'Pending request left password inputs enabled');
    assert(button('取消').disabled && button('正在修改…').disabled, 'Pending request left form actions enabled');
    fixture.releasePassword(); await waitFor(() => !field('当前密码'));
    assert(localStorage.getItem(key) === 'profile-test-only' && authState.user, 'Successful change replaced the current session');
    await open(); assert(['当前密码', '新密码', '确认新密码'].every(label => field(label).value === ''), 'Successful change retained input');
    fill('当前密码', 'test-cancel-password'); button('取消').click(); await waitFor(() => !field('当前密码'));
    await open(); assert(field('当前密码').value === '', 'Cancel retained password');
    fill('当前密码', 'test-leave-password'); document.querySelector('#app .back-button').click();
    await waitFor(() => document.querySelector('#app .menu-row'));
    [...document.querySelectorAll('#app .menu-row')].find(b => b.textContent.includes('账户与隐私')).click();
    await waitFor(() => button('修改密码')); await open(); assert(field('当前密码').value === '', 'Leaving account pane retained input');
    return ['length, equality and confirmation validation; recoverable failures; duplicate submits; disabled inputs; success/cancel/leave cleanup'];
  });
}

export async function verifyProfileLoading() {
  return withProfileFixture(async fixture => {
    fixture.profile.interests = ['music'];
    fixture.profileReadGate = new Promise(resolve => { fixture.releaseProfileRead = resolve; });
    await router.push('/more');
    await waitFor(() => document.querySelector('#app .profile-status'));
    const edit = () => document.querySelector('#app .edit-profile');
    const adjust = () => document.querySelector('#app .section-heading button');
    assert(!edit() && adjust().disabled, 'Profile editors are available before data loads');
    adjust().click();
    assert(!document.querySelector('#app .profile-form, #app .personal-settings form'), 'An editor opened with demo data');
    fixture.releaseProfileRead();
    await waitFor(() => !adjust().disabled);
    adjust().click();
    await waitFor(() => document.querySelector('#app .personal-settings form'));
    const selected = [...document.querySelectorAll('#app .interest-grid input:checked')];
    assert(selected.length === 1 && selected[0].parentElement.textContent.includes('音乐'), 'Editor did not receive loaded interests');
    document.querySelector('#app .personal-settings .save').click();
    await waitFor(() => document.querySelector('#app .profile-header'));
    assert(JSON.stringify(fixture.profilePatches) === JSON.stringify([{ interests: ['music'] }]), 'Saving replaced server interests with demo tags');
    // Both server and network failures must leave editors locked until a successful retry.
    for (const network of [false, true]) {
      await router.push('/calendar');
      fixture.profileStatus = network ? 200 : 503; fixture.profileNetworkError = network;
      await router.push('/more');
      await waitFor(() => document.querySelector('#app .profile-status [role="alert"]'));
      assert(!edit() && adjust().disabled, 'Failed loading unlocked demo data for persistence');
      fixture.profileStatus = 200; fixture.profileNetworkError = false;
      document.querySelector('#app .profile-status button').click();
      await waitFor(() => edit() && !edit().disabled);
      assert(document.querySelectorAll('#app .interest-tag').length === 1, 'Retry failed to restore saved interests');
      edit().click();
      await waitFor(() => document.querySelector('#app input[aria-label="昵称"]'));
      assert(document.querySelector('#app input[aria-label="昵称"]').value === fixture.profile.display_name, 'Profile editor did not receive loaded data');
    }
    return ['slow load blocks both editors; saved interests preserved; server/network failures stay locked; retry restores editing'];
  });
}

export async function verifyExpiredProfileSession() {
  return withProfileFixture(async fixture => {
    const key = 'livelife.auth.token';
    for (const operation of ['read', 'profile', 'interests']) {
      await router.push('/calendar');
      // Exercise both storage modes, including removal of a leftover token in the other store.
      localStorage.setItem(key, 'profile-test-only'); sessionStorage.setItem(key, 'profile-test-only');
      authState.user = { id: crypto.randomUUID(), email: 'test@pku.edu.cn' };
      fixture.profileStatus = operation === 'read' ? 401 : 200;
      await router.push('/more');
      if (operation !== 'read') {
        await waitFor(() => document.querySelector('#app .edit-profile')?.disabled === false);
        document.querySelector(operation === 'profile' ? '#app .edit-profile' : '#app .section-heading button').click();
        await waitFor(() => document.querySelector(operation === 'profile' ? '#app .profile-form' : '#app .personal-settings form'));
        fixture.profileStatus = 401;
        if (operation === 'profile') document.querySelector('#app .profile-form').requestSubmit();
        else document.querySelector('#app .personal-settings .save').click();
      }
      await waitFor(() => localStorage.getItem(key) === null && sessionStorage.getItem(key) === null);
      assert(authState.user === null, `${operation} failure left the current user logged in`);
      await waitFor(() => document.querySelector('#app .guest-header'));
      [...document.querySelectorAll('#app .menu-row')].find(button => button.textContent.includes('账户与隐私')).click();
      await waitFor(() => document.querySelector('#app .guest-guide'));
      assert(!document.querySelector('#app .account-info'), 'Expired account still displays the old email');
      const actions = [...document.querySelectorAll('#app button')].filter(button => ['退出登录', '注销账号'].includes(button.textContent.trim()));
      assert(actions.length === 0, 'Expired account actions remain available');
    }
    await router.push('/calendar');
    await router.push('/more');
    await waitFor(() => document.querySelector('#app .guest-header'));
    assert(!document.querySelector('#app .edit-profile, #app .profile-form'), 'Signed-out page still offers a profile editor');
    assert([...document.querySelectorAll('#app button')].some(button => button.textContent.trim() === '登录/注册'), 'Signed-out page has no login entry');
    return ['GET/PATCH 401 clear both token stores and current user; account actions removed; signed-out page offers login instead of an editor'];
  });
}

export async function verifyEmptyProfile() {
  return withProfileFixture(async () => {
    // Re-mount twice to catch defaults being restored on refresh/navigation.
    for (let attempt = 0; attempt < 2; attempt++) {
      await router.push('/more');
      await waitFor(() => document.querySelector('#app .profile-copy h1')?.textContent === '回归测试用户');
      assert(document.querySelectorAll('#app .interest-tag').length === 0, 'Empty interests were replaced by demo tags');
      document.querySelector('#app .edit-profile').click();
      await waitFor(() => document.querySelector('#app textarea[aria-label="个人介绍"]'));
      assert(document.querySelector('#app textarea[aria-label="个人介绍"]').value === '', 'Empty bio was replaced by demo text');
      await router.push('/calendar');
    }
    return ['empty interests and bio survive page re-mounts'];
  });
}

export async function verifyDeletionSession() {
  return withProfileFixture(async fixture => {
    const userId = authState.user.id;
    for (const [status, network] of [[400, false], [503, false], [400, true]]) {
      fixture.deleteStatus = status; fixture.deleteNetworkError = network;
      let failed = false;
      try { await deleteAccount('test-only-wrong-password'); } catch { failed = true; }
      assert(failed, 'Failed deletion was reported as successful');
      assert(localStorage.getItem('livelife.auth.token') === 'profile-test-only' && authState.user?.id === userId,
        'Failed deletion cleared the login state');
    }
    fixture.deleteNetworkError = false; fixture.deleteStatus = 204;
    await deleteAccount('test-only-password');
    assert(localStorage.getItem('livelife.auth.token') === null && sessionStorage.getItem('livelife.auth.token') === null
      && authState.user === null, 'Successful deletion did not clear the login state');
    return ['wrong password, server failure and network failure preserve session; successful deletion clears it'];
  });
}

export async function verifyProfileConfiguration() {
  return withProfileFixture(async fixture => {
    const sha = 'a'.repeat(40);
    const config = { backend_mode: 'fixed', backend_sha: sha, api_base_url: `${location.origin}/api/versions/be-${sha}/` };
    previewState.enabled = true; previewState.config = config;
    // Preview mode scopes the token to backend origin+path, so re-write the fixture token under that key.
    // writeAuthToken() bumps the session revision, so restore the synthetic user afterwards.
    writeAuthToken('profile-test-only');
    authState.user = { id: crypto.randomUUID(), email: 'test@pku.edu.cn' };
    assert((await fetchProfile()).ok, 'Matching backend was rejected');
    for (const response of [null, 'invalid', 'b'.repeat(40)]) {
      fixture.sha = response;
      const result = await fetchProfile();
      assert(!result.ok && result.error.includes('版本'), 'Invalid backend SHA was accepted');
    }
    previewState.config = { ...config, backend_mode: 'staging' };
    assert((await fetchProfile()).ok, 'Staging refused a valid updated SHA');
    const android = { ...config, apk_id: 'b'.repeat(32), version_code: 7, frontend_sha: sha,
      status_url: `${location.origin}/downloads/android/build-${'b'.repeat(32)}/status.json` };
    androidState.config = android; fixture.sha = sha;
    fixture.status = { ...android, status: 'ready', expires: Date.now() / 1000 + 3600 };
    assert((await fetchProfile()).ok, 'Ready APK was rejected');
    const requests = fixture.profileRequests;
    for (const status of [{ status: 'released' }, { status: 'ready', expires: 1 }, { offline: true }]) {
      fixture.status = { ...android, expires: Date.now() / 1000 + 3600, ...status };
      fixture.statusOffline = Boolean(status.offline);
      assert(!(await fetchProfile()).ok && !(await updateProfile({ bio: 'blocked' })).ok, 'Invalid APK was allowed to access profiles');
      assert(fixture.profileRequests === requests, 'Profile request escaped the APK status gate');
    }
    return ['matching/missing/malformed/mismatched SHA; staging updates; ready/released/expired/offline APK gates'];
  });
}


export async function verifyAvatarSelection() {
  return withProfileFixture(async fixture => {
    const button = text => [...document.querySelectorAll('#app button')].find(b => b.textContent.trim() === text);
    const edit = () => document.querySelector('#app button[aria-label="编辑个人资料"]');
    const choose = label => document.querySelector(`#app button[aria-label="选择${label}头像"]`);
    await router.push('/more'); await waitFor(() => edit() && !edit().disabled);
    edit().click(); await waitFor(() => choose('小星星'));
    choose('小星星').click(); button('取消').click(); await waitFor(() => edit());
    assert(fixture.profilePatches.length === 0, 'Cancel sent a write');
    edit().click(); await waitFor(() => choose('燕园同学'));
    assert(choose('燕园同学').getAttribute('aria-pressed') === 'true', 'Cancel retained draft');
    choose('小树叶').click(); fixture.profileStatus = 503; button('保存资料').click();
    await waitFor(() => document.querySelector('#app .profile-form [role="alert"]'));
    assert(choose('小树叶').getAttribute('aria-pressed') === 'true', 'Failure lost draft');
    assert(!document.querySelector('#app .profile-header'), 'Failed save navigated away');
    fixture.profileStatus = 200; button('保存资料').click(); await waitFor(() => edit());
    assert(fixture.profile.avatar_id === 'leaf', 'Avatar was not sent to backend');
    await router.push('/calendar'); await router.push('/more'); await waitFor(() => edit() && !edit().disabled);
    edit().click(); await waitFor(() => choose('小树叶'));
    assert(choose('小树叶').getAttribute('aria-pressed') === 'true', 'Reentry did not restore avatar');
    return 'avatar selection, cancel, failure, save and reentry passed (mock API)';
  });
}

export async function verifyGuestState() {
  const key = 'livelife.auth.token', originalRoute = router.currentRoute.value.fullPath;
  const local = localStorage.getItem(key), session = sessionStorage.getItem(key), user = authState.user;
  try {
    localStorage.removeItem(key); sessionStorage.removeItem(key); authState.user = null;
    await router.push('/calendar');
    await router.push('/more');
    await waitFor(() => document.querySelector('#app .guest-header'));
    const login = () => [...document.querySelectorAll('#app button')].find(button => button.textContent.trim() === '登录/注册');
    assert(!document.querySelector('#app .edit-profile, #app .profile-form'), 'Guest page offers a profile editor');
    assert(!document.querySelector('#app .guest-header h1')?.textContent.includes('燕园'), 'Guest page renders the demo identity');
    assert(login(), 'Guest page has no login entry');
    document.querySelector('#app .favorites-entry').click();
    await waitFor(() => router.currentRoute.value.path === '/onboarding');
    assert(router.currentRoute.value.query.returnTo === '/more?pane=favorites', 'Guest entry lost the return target');
    const cancel = [...document.querySelectorAll('#app button')].find(button => button.textContent.trim().startsWith('暂不登录'));
    assert(cancel, 'Login page has no guest exit');
    cancel.click();
    await waitFor(() => router.currentRoute.value.path === '/more');
    await waitFor(() => document.querySelector('#app .guest-header'));
    for (const pane of ['favorites', 'profile', 'interests', 'permissions']) {
      await router.push(`/more?pane=${pane}`);
      await waitFor(() => router.currentRoute.value.path === '/onboarding');
      router.back();
      await waitFor(() => router.currentRoute.value.path === '/more');
      await waitFor(() => document.querySelector('#app .guest-header'));
      assert(!router.currentRoute.value.query.pane, 'Back returned to an unclean protected history entry');
    }
    return ['guest page shows a neutral identity with a login entry; a protected pane routes to login; cancel returns to /more without looping'];
  } finally {
    await router.push('/calendar'); authState.user = user;
    if (local === null) localStorage.removeItem(key); else localStorage.setItem(key, local);
    if (session === null) sessionStorage.removeItem(key); else sessionStorage.setItem(key, session);
    await router.push(originalRoute);
  }
}

export async function verifyAccountPanels() {
  return withProfileFixture(async fixture => {
    const frame = () => new Promise(r => requestAnimationFrame(r));
    const openMenu = text => [...document.querySelectorAll('#app .menu-row')].find(b => b.textContent.includes(text)).click();
    for (const target of ['profile', 'interests', 'permissions', 'favorites']) {
      await router.push('/calendar'); await router.push(`/more?pane=${target}`);
      await waitFor(() => document.querySelector('#app .pane-heading'));
      const titles = {profile:'编辑资料',interests:'兴趣小档案',permissions:'通知设置',favorites:'收藏列表'};
      assert(document.querySelector('#app .pane-heading h1').textContent === titles[target], `Lost ${target} return target`);
      if (target === 'profile') assert(document.querySelector('#app input[aria-label="昵称"]').value === fixture.profile.display_name, 'Editor opened before saved data loaded');
      writeAuthToken(null); await waitFor(() => document.querySelector('#app .guest-header'));
      assert(!document.querySelector('#app .profile-form, #app .personal-settings, #app .favorites-list'), 'Expired account retained a protected panel');
      writeAuthToken('profile-test-only'); authState.user = {id:crypto.randomUUID(),email:'test@pku.edu.cn'}; await frame();
    }
    await router.push('/calendar'); await router.push('/more');
    await waitFor(() => document.querySelector('#app .profile-bio'));
    assert(document.querySelector('#app .profile-bio').textContent.includes('还没有填写简介'), 'Empty bio became a demo biography');
    await router.push('/calendar');
    fixture.profileReadGate = new Promise(resolve => { fixture.releaseProfileRead = resolve; });
    const requests = fixture.profileRequests;
    await router.push('/more'); await waitFor(() => fixture.profileRequests > requests);
    fixture.profile = { ...fixture.profile, display_name:'另一个真实账号', bio:'新账号简介', interests:[] };
    fixture.profileReadGate = null;
    writeAuthToken('profile-account-B'); authState.user = {id:crypto.randomUUID(),email:'test@pku.edu.cn'};
    await waitFor(() => document.querySelector('#app .profile-header h1')?.textContent === '另一个真实账号');
    fixture.releaseProfileRead(); await frame(); await frame();
    assert(document.querySelector('#app .profile-header h1')?.textContent === '另一个真实账号', 'Late account A response replaced account B');
    // A failed restoration must not discard a recoverable credential.
    await router.push('/calendar'); authState.user = null; fixture.authStatus = 503;
    await router.push('/more'); await waitFor(() => document.querySelector('#app .profile-status [role="alert"]'));
    assert((localStorage.getItem('livelife.auth.token') || sessionStorage.getItem('livelife.auth.token')) === 'profile-account-B', '503 cleared the stored credential');
    fixture.authStatus = 200; document.querySelector('#app .profile-status button').click();
    await waitFor(() => document.querySelector('#app .profile-bio'));
    openMenu('账户与隐私'); await waitFor(() => document.querySelector('#app .account-info'));
    assert(document.querySelector('#app .account-info').textContent.includes('test@pku.edu.cn'), 'Retry did not restore the account identity');
    return ['all four return panels; editor initialized after load; expiry removes protected panels; empty bio; 503 restoration retry'];
  });
}

export async function verifyAccountRestoration() {
  return withProfileFixture(async fixture => {
    fixture.authStatus = 401;
    fixture.authGate = new Promise(resolve => { fixture.releaseAuth = resolve; });
    const pending = restoreSession();
    await waitFor(() => fixture.authRequests === 1);
    writeAuthToken('profile-test-only', true);
    const next = {id:crypto.randomUUID(),email:'new-session@pku.edu.cn'}; authState.user = next;
    fixture.releaseAuth(); await pending;
    assert(localStorage.getItem('livelife.auth.token') === 'profile-test-only' && authState.user.id === next.id, 'Late 401 removed a newer identity with the same token');
    fixture.authGate = null;
    await restoreSession();
    assert(!localStorage.getItem('livelife.auth.token') && authState.user === null, 'Current 401 did not clear identity');
    return ['late restore 401 cannot remove a new identity; current 401 clears the session'];
  });
}
