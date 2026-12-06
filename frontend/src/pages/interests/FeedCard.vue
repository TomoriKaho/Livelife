<script setup lang="ts">
import type { ContentArticle } from '../../api/content';
import type { ArticleBookmark } from '../../api/article-bookmarks';
import { processingLabels } from '../../api/content-processing';
import ArticleBookmarkButton from '../../components/ArticleBookmarkButton.vue';
defineProps<{ item: ContentArticle | ArticleBookmark }>();
</script>

<template>
  <article v-sketch class="feed-card sketch sketch-white sketch-cast" data-cast="blue">
    <p class="source">{{ item.source_name || '来源名称缺失' }} · {{ item.platform }}</p>
    <h3>{{ item.title || '未提供标题' }}</h3>
    <p v-if="'available' in item && !item.available" role="status">内容已不可用 · 以下为收藏时的识别信息</p>
    <p class="excerpt">{{ item.excerpt || '暂无正文摘录' }}</p>
    <template v-if="item.processing">
      <p class="source">{{ processingLabels[item.processing.state] }}<span v-if="item.processing.error"> · 稍后刷新或由后台重试</span></p>
      <div v-if="item.processing.tags.length" class="tags"><span v-for="tag in item.processing.tags" :key="tag.tag">{{ tag.label }}</span></div>
      <p v-if="item.processing.summary_quote" class="excerpt"><strong>Agent 选取的原文摘要：</strong>{{ item.processing.summary_quote }}</p>
      <details><summary>查看分类依据与版本</summary><p v-for="tag in item.processing.tags" :key="tag.tag">{{ tag.label }}：{{ tag.quote }}</p>
        <p>处理版本：{{ item.processing.version }}</p><p>内容指纹：{{ item.processing.content_hash }}</p><p v-if="item.processing.job_id">任务：{{ item.processing.job_id }}</p>
        <p v-if="item.processing.processed_at">完成：{{ new Date(item.processing.processed_at).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }) }}（北京时间）</p>
      </details>
    </template>
    <p class="date">{{ item.published_at ? `发布于 ${new Date(item.published_at).toLocaleString('zh-CN')}` : '发布时间未知' }}</p>
    <a v-if="item.source_url" :href="item.source_url" target="_blank" rel="noopener noreferrer">阅读原文 ↗</a>
    <span v-else class="source">暂无原文链接</span>
    <ArticleBookmarkButton :id="item.id" :title="item.title" />
  </article>
</template>

<style scoped>
.feed-card { padding: 16px; background: transparent; overflow-wrap: anywhere; }
.source, .date { color: var(--muted); font-size: 12px; }
h3 { margin: 8px 0; font-size: 17px; font-weight: 500; }
.excerpt { margin: 8px 0; font-size: 14px; line-height: 1.7; white-space: pre-wrap; }
a { display: inline-block; padding: 8px 0; color: #326b98; }
.tags { display: flex; flex-wrap: wrap; gap: 8px; }.tags span { background: #f7ebbd; border-radius: 10px; padding: 5px 10px; font-size: 13px; }details { font-size: 12px; overflow-wrap: anywhere; line-height: 1.7; }summary { padding: 10px 0; cursor: pointer; }
</style>
