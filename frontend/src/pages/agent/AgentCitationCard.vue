<script setup lang="ts">
import { computed } from 'vue';
import type { AgentCitation } from '../../api/agent';
import AgentCitationLinks from './AgentCitationLinks.vue';
import AgentIcon from './AgentIcon.vue';

const props = defineProps<{ citation: AgentCitation }>();
const emit = defineEmits<{ navigate: [event: MouseEvent] }>();
const snippet = computed(() => (props.citation.snippet ?? '')
  .split(/\r\n?|\n/)
  .flatMap(line => {
    if (!line.includes('\uFFFC')) return [line];
    const text = line.replace(/\uFFFC+/g, ' ').trim();
    return text ? [text] : [];
  })
  .join('\n').trim());
</script>

<template>
  <div class="citation-card">
    <div class="citation-meta">
      <span class="citation-number">来源 {{ citation.rank }}</span>
      <span v-if="!citation.published_at" class="citation-platform">{{ citation.platform }}</span>
      <AgentCitationLinks :citation="citation" @navigate="emit('navigate', $event)" />
    </div>
    <details v-if="snippet">
      <summary>
        <strong class="citation-title">{{ citation.title || '未命名资料' }}</strong>
        <AgentIcon name="chevron" />
      </summary>
      <p class="citation-snippet">{{ snippet }}</p>
    </details>
    <strong v-else class="citation-title">{{ citation.title || '未命名资料' }}</strong>
  </div>
</template>

<style scoped>
.citation-card { min-width: 0; padding: 4px 10px; border: 1px solid #7c9eb433; border-radius: 10px; background: #fff8; color: var(--ink); }
.citation-meta { display: flex; align-items: center; gap: 8px; min-height: 24px; color: var(--muted); font-size: 11px; }
.citation-number { flex: none; font-weight: 600; color: var(--ink); }
.citation-platform { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.citation-actions { margin-left: auto; justify-content: flex-end; }
.citation-card summary { display: flex; align-items: center; gap: 6px; min-height: 28px; cursor: pointer; list-style: none; }
.citation-card summary::-webkit-details-marker { display: none; }
.citation-title { display: block; min-width: 0; font-size: 13px; line-height: 1.5; overflow-wrap: anywhere; }
details:not([open]) .citation-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.citation-card .agent-icon { width: 14px; height: 14px; margin-left: auto; color: var(--muted); transform: rotate(90deg); }
details[open] .agent-icon { transform: rotate(-90deg); }
.citation-snippet { margin: 3px 0 6px; font-size: 12px; line-height: 1.5; overflow-wrap: anywhere; white-space: pre-line; color: var(--muted); }
</style>
