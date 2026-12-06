<script setup lang="ts">
import { computed } from 'vue';
import { RouterLink } from 'vue-router';
import { authState, readAuthToken } from '../api/auth';
import { articleBookmarks as bookmarks } from '../state/article-bookmarks';
const props = defineProps<{ id: string; title: string | null }>();
const signedIn = computed(() => { void authState.revision; return !!readAuthToken(); });
</script>
<template>
  <div class="article-bookmark">
    <RouterLink v-if="!signedIn" to="/onboarding">登录后收藏文章</RouterLink>
    <template v-else>
      <button v-sketch class="sketch" type="button" :aria-pressed="bookmarks.state.saved[id] === true" :aria-label="`${bookmarks.state.saved[id] ? '取消收藏文章' : '收藏文章'}：${title || '未提供标题'}`"
        :disabled="bookmarks.state.busy[id] || bookmarks.state.saved[id] === undefined" @click="bookmarks.toggle(props.id)">{{ bookmarks.state.busy[id] ? '正在确认…' : bookmarks.state.saved[id] === undefined ? '读取收藏状态…' : bookmarks.state.saved[id] ? '取消文章收藏' : '收藏文章' }}</button>
      <p v-if="bookmarks.state.errors[id]" role="alert">{{ bookmarks.state.errors[id] }} <button type="button" @click="bookmarks.membership([id])">重载确认</button></p>
    </template>
  </div>
</template>
<style scoped>
.article-bookmark { margin: 14px 4px 4px; }button,a { min-height: 44px; padding: 10px 14px; display: inline-flex; align-items: center; background: transparent; color: var(--ink); font: inherit; }button:disabled { opacity: .65; }p { font-size: 13px; line-height: 1.7; overflow-wrap: anywhere; }
</style>
