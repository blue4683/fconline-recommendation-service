<script setup lang="ts">
withDefaults(
  defineProps<{
    size?: number;
    label?: string;
  }>(),
  {
    size: 16,
    label: undefined,
  },
);
</script>

<template>
  <span
    class="apple-spinner"
    :style="{ '--spinner-size': `${size}px` }"
    :role="label ? 'img' : undefined"
    :aria-label="label"
    :aria-hidden="label ? undefined : 'true'"
  >
    <span v-for="n in 12" :key="n" class="spoke" />
  </span>
</template>

<style scoped>
.apple-spinner {
  position: relative;
  display: inline-block;
  width: var(--spinner-size, 16px);
  height: var(--spinner-size, 16px);
  flex-shrink: 0;
  vertical-align: middle;
}

.spoke {
  position: absolute;
  left: 50%;
  top: 0;
  width: 9%;
  height: 28%;
  margin-left: -4.5%;
  border-radius: 999px;
  background: currentColor;
  transform-origin: 50% 178%;
  opacity: 0.2;
  animation: apple-spin-fade 1s linear infinite;
}

.spoke:nth-child(1) { transform: rotate(0deg); animation-delay: -0.916s; }
.spoke:nth-child(2) { transform: rotate(30deg); animation-delay: -0.833s; }
.spoke:nth-child(3) { transform: rotate(60deg); animation-delay: -0.75s; }
.spoke:nth-child(4) { transform: rotate(90deg); animation-delay: -0.666s; }
.spoke:nth-child(5) { transform: rotate(120deg); animation-delay: -0.583s; }
.spoke:nth-child(6) { transform: rotate(150deg); animation-delay: -0.5s; }
.spoke:nth-child(7) { transform: rotate(180deg); animation-delay: -0.416s; }
.spoke:nth-child(8) { transform: rotate(210deg); animation-delay: -0.333s; }
.spoke:nth-child(9) { transform: rotate(240deg); animation-delay: -0.25s; }
.spoke:nth-child(10) { transform: rotate(270deg); animation-delay: -0.166s; }
.spoke:nth-child(11) { transform: rotate(300deg); animation-delay: -0.083s; }
.spoke:nth-child(12) { transform: rotate(330deg); animation-delay: 0s; }

@keyframes apple-spin-fade {
  0% { opacity: 1; }
  100% { opacity: 0.16; }
}

@media (prefers-reduced-motion: reduce) {
  .spoke {
    animation: none;
    opacity: 0.55;
  }
}
</style>
