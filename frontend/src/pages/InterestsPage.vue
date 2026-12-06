<script lang="ts">
export const pageMeta = {
  key: 'interests', id: 'D-05', title: '兴趣广场', placeholder: '公开内容与原文阅读',
  label: 'INTERESTS', eyebrow: '', icon: 'star', accent: 'pink', nav: 'interests',
  back: false, heading: false, footer: false,
};
</script>

<script setup lang="ts">
import { ref, watch, onMounted, onBeforeUnmount } from 'vue';
import FeedCard from './interests/FeedCard.vue';
import { useContentFeed } from './interests/useContentFeed';
import RecommendationList from '../components/RecommendationList.vue';
import { authState } from '../api/auth';
import { articleBookmarks as bookmarks } from '../state/article-bookmarks';
import { interestLabels } from '../api/content-processing';
const filters = ref({ keyword: '', platform: '', source_name: '', tag: '' });
const view = ref('all');
const recommendationRevision = ref(0);
const { items, loading, error, nextOffset, reload, loadMore, retry } = useContentFeed(filters);
function refreshPrivate() {
  if (view.value === 'saved') void bookmarks.load();
  else void bookmarks.membership(items.value.map(item => item.id));
}
watch([() => authState.revision, view], refreshPrivate);
watch(items, () => { if (view.value === 'all') void bookmarks.membership(items.value.map(item => item.id)); });
function refresh() { recommendationRevision.value++; reload(); refreshPrivate(); }
const focus = () => { if (!document.hidden) refresh(); };
onMounted(() => { window.addEventListener('focus', focus); document.addEventListener('visibilitychange', focus); });
onBeforeUnmount(() => { window.removeEventListener('focus', focus); document.removeEventListener('visibilitychange', focus); });
</script>

<template>
  <section class="interests-page" aria-labelledby="page-title">
    <header><h1 id="page-title">兴趣广场</h1><p class="hint">查看信息库中的公开内容，打开来源原文。</p></header>
    <div class="views" role="tablist" aria-label="内容范围"><button type="button" role="tab" :aria-selected="view === 'all'" @click="view = 'all'">公开内容</button><button type="button" role="tab" :aria-selected="view === 'saved'" @click="view = 'saved'">我的文章收藏</button></div>
    <form v-if="view === 'all'" class="filters" @submit.prevent="refresh">
      <label>兴趣标签<select v-model="filters.tag"><option value="">全部内容</option><option v-for="(label, id) in interestLabels" :key="id" :value="id">{{ label }}</option></select></label>
      <p class="hint">标签筛选使用有效分类；尚未分类的文章仍可在“全部内容”查看。手动筛选不改变账号兴趣。</p>
      <label>搜索内容<input v-model="filters.keyword" type="search" maxlength="500" placeholder="标题、正文或来源关键词" /></label>
      <details>
        <summary>按平台或来源筛选</summary>
        <label>平台标识<input v-model="filters.platform" maxlength="64" placeholder="如 wechat；留空查看全部" /></label>
        <label>来源名称<input v-model="filters.source_name" maxlength="500" placeholder="填写卡片上的完整来源名称" /></label>
        <p class="hint">平台和来源均精确匹配，可组合筛选。</p>
      </details>
      <button v-sketch class="action sketch sketch-white" type="submit">刷新内容</button>
    </form>
    <p v-if="view === 'all'" class="hint">推荐区按账号偏好或通用规则展示；下方公开内容列表应用当前筛选条件。</p>
    <RecommendationList v-if="view === 'all'" :refresh-revision="recommendationRevision" />
    <section v-if="view === 'all'" :aria-busy="loading" aria-label="公开内容列表">
      <p role="status">{{ loading ? '正在读取内容…' : `已显示 ${items.length} 条` }}</p>
      <div class="feed-list"><FeedCard v-for="item in items" :key="item.id" :item="item" /></div>
      <div v-if="error" role="alert"><p>{{ error }}</p><button class="action" type="button" :disabled="loading" @click="retry">重试</button></div>
      <p v-else-if="!loading && !items.length" class="hint">暂无符合条件的内容，请更换关键词或清空筛选。</p>
      <button v-if="nextOffset !== null && !error" class="action" type="button" :disabled="loading" @click="loadMore">{{ loading ? '正在加载…' : '加载更多' }}</button>
    </section>
    <section v-else aria-label="我的文章收藏" :aria-busy="bookmarks.state.loading">
      <p class="hint">文章收藏与活动收藏分别保存，不生成活动提醒。共 {{ bookmarks.state.total }} 条。</p>
      <button type="button" class="action" @click="bookmarks.load()">刷新文章收藏</button>
      <p v-if="bookmarks.state.loading" role="status">正在读取文章收藏…</p>
      <p v-if="bookmarks.state.error" role="alert">{{ bookmarks.state.error }} <button type="button" @click="bookmarks.load()">重试</button></p>
      <p v-else-if="!bookmarks.state.loading && !bookmarks.state.items.length">还没有收藏文章，可以到公开内容中发现感兴趣的原文。</p>
      <div class="feed-list"><FeedCard v-for="item in bookmarks.state.items" :key="item.id" :item="item" /></div>
      <button v-if="bookmarks.state.next !== null" class="action" type="button" :disabled="bookmarks.state.loading" @click="bookmarks.load(true)">加载更多收藏</button>
    </section>
  </section>
</template>

<style scoped>
.interests-page { display: flex; flex-direction: column; gap: 12px; padding-bottom: 24px; }
h1 { margin: 0; font-size: 26px; text-decoration: underline; text-decoration-color: #ffdf32; text-underline-offset: 6px; }
.hint { color: var(--muted); font-size: 13px; line-height: 1.7; }
.filters, label { display: flex; flex-direction: column; gap: 8px; }
label { margin: 10px 0; font-size: 14px; }
input { box-sizing: border-box; min-width: 0; width: 100%; padding: 12px; border: 1px solid var(--muted); border-radius: 10px; background: transparent; color: var(--ink); font: inherit; }
select { padding: 12px; background: transparent; color: var(--ink); font: inherit; min-width: 0; }.views { display: flex; gap: 12px; flex-wrap: wrap; }.views button { padding: 12px; min-height: 44px; background: transparent; color: var(--ink); }.views button[aria-selected="true"] { text-decoration: underline; text-decoration-color: #e0b732; text-underline-offset: 7px; }
summary { cursor: pointer; padding: 10px 0; }
.action { padding: 12px 16px; margin: 8px 2px; color: var(--ink); background: transparent; font: inherit; cursor: pointer; }
.action:disabled { opacity: .6; cursor: wait; }
.feed-list { display: flex; flex-direction: column; gap: 14px; }
</style>
