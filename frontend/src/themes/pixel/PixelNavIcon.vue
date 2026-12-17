<script setup lang="ts">
defineProps<{ name: string }>();
</script>

<template>
  <svg class="icon pixel-nav-icon" viewBox="0 0 24 24" aria-hidden="true" shape-rendering="crispEdges" style="stroke:none">
    <g v-if="name === 'map'">
      <path fill="#5e5539" d="M2 6h3V5h3V4h3v2h4v1h3V5h4v15h-3v1h-4v-1h-4v-1H8v1H5v1H2z"/>
      <path fill="#a5c576" d="M4 8h3V7h2v10H6v1H4zM16 9h3V8h1v10h-4z"/>
      <path fill="#80b8bc" d="M11 8h2v2h2v7h-2v-1h-2z"/><path fill="#fff1be" d="M4 13h3v-2h4v2H8v2H4z"/>
    </g>
    <g v-else-if="name === 'calendar'">
      <path fill="#644a38" d="M3 5h3V2h3v3h6V2h3v3h3v16H3z"/><path fill="#be7652" d="M5 7h14v3H5z"/>
      <path fill="#fff1c4" d="M5 11h14v8H5z"/><path fill="#719775" d="M7 13h3v3H7zM13 13h3v3h-3z"/>
    </g>
    <g v-else-if="name === 'star'">
      <path fill="#765434" d="M10 2h4v3h2v3h6v4h-3v3h-2v6h-4v-2h-3v2H6v-6H4v-3H2V8h6V5h2z"/>
      <path fill="#f2bc53" d="M11 5h2v3h2v2h5v1h-3v3h-2v4h-2v-2h-3v2H8v-5H6v-2H4v-1h6V8h1z"/>
    </g>
    <g v-else-if="name === 'agent'">
      <path fill="#365568" d="M7 2h10v2h3v3h1v7h-3v3h-3v2h1v3H8v-3h1v-2H6v-3H3V7h1V4h3z"/>
      <path fill="#88cde6" d="M8 4h8v2h2v7h-3v2H9v-2H6V7h2z"/><path fill="#33444b" d="M8 8h2v3H8zM14 8h2v3h-2z"/><path fill="#deb570" d="M10 19h4v2h-4z"/>
    </g>
    <g v-else>
      <path fill="#695238" d="M6 2h14v20H4V4h2z"/><path fill="#e2b575" d="M7 4h11v15H7z"/><path fill="#fff1bf" d="M6 19h12v1H6z"/>
      <path fill="#6d825e" d="M11 6h4v4h-4zM9 13h2v-2h4v2h2v3H9z"/>
    </g>
  </svg>
</template>
