import type { Profile } from '../types';
import type { ProfilePatch, ProfileResult } from '../api/profile';

export const avatarOptions = [
  { id: 'student', label: '燕园同学' }, { id: 'star', label: '小星星' }, { id: 'leaf', label: '小树叶' },
] as const;
export const avatarId = (value: unknown): Profile['avatar_id'] => avatarOptions.some(item => item.id === value) ? value as Profile['avatar_id'] : 'student';
interface Driver { read(): Promise<ProfileResult<Profile>>; write(patch: ProfilePatch): Promise<ProfileResult<Profile>> }
export function createProfileEditor(driver: Driver, identity: () => string, initial: { nickname: string; bio: string; avatar: string }) {
  let generation = 0, reads = 0, forms = 0;
  const api = {
    state: { profile: { ...initial }, draft: { ...initial }, loading: false, loaded: false, saving: false, error: '', saveError: '', interests: [] as string[] },
    reset() {
      generation++; reads++; forms++;
      Object.assign(api.state.profile, initial); Object.assign(api.state.draft, initial);
      Object.assign(api.state, { loading: false, loaded: false, saving: false, error: '', saveError: '', interests: [] });
    },
    begin() { forms++; Object.assign(api.state.draft, api.state.profile); api.state.saveError = ''; },
    cancel() { forms++; Object.assign(api.state.draft, api.state.profile); api.state.saveError = ''; },
    async load() {
      const account = identity(), current = generation, request = ++reads;
      api.state.loading = true; api.state.loaded = false; api.state.error = '';
      const valid = () => current === generation && request === reads && account === identity();
      try {
        const result = await driver.read();
        if (!valid()) return;
        if (!result.ok) { api.state.error = result.error; return result; }
        Object.assign(api.state.profile, { nickname: result.data.display_name || initial.nickname, bio: result.data.bio, avatar: avatarId(result.data.avatar_id) });
        Object.assign(api.state.draft, api.state.profile);
        api.state.interests = [...result.data.interests]; api.state.loaded = true;
        return result;
      } catch { if (valid()) api.state.error = '资料读取失败，请重试。'; }
      finally { if (valid()) api.state.loading = false; }
    },
    async save() {
      if (!api.state.loaded || api.state.loading || api.state.saving || !api.state.draft.nickname.trim()) return false;
      const account = identity(), current = generation, form = forms;
      const valid = () => current === generation && form === forms && account === identity();
      api.state.saving = true; api.state.saveError = ''; reads++;
      try {
        const patch = { display_name: api.state.draft.nickname.trim(), bio: api.state.draft.bio.trim(), avatar_id: avatarId(api.state.draft.avatar) };
        const result = await driver.write(patch);
        if (!valid()) return false;
        if (!result.ok) { api.state.saveError = result.error; return false; }
        if (result.data.avatar_id !== patch.avatar_id) { api.state.saveError = '后端未确认头像保存，请重新读取资料并确认后端版本。'; return false; }
        Object.assign(api.state.profile, { nickname: result.data.display_name, bio: result.data.bio, avatar: result.data.avatar_id });
        Object.assign(api.state.draft, api.state.profile);
        api.state.interests = [...result.data.interests];
        return true;
      } catch { if (valid()) api.state.saveError = '资料保存失败，请重试或重新读取确认。'; return false; }
      finally { if (current === generation && account === identity()) api.state.saving = false; }
    },
  };
  return api;
}
