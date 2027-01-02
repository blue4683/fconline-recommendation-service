/**
 * Apple HIG 적응형 라이트/다크 테마 관리.
 * 기본은 OS 설정(prefers-color-scheme)을 자동 추종하고, 사용자가 수동 전환하면 선택을 기억한다.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue';

export type ThemePreference = 'system' | 'light' | 'dark';
export type ResolvedTheme = 'light' | 'dark';

export const THEME_STORAGE_KEY = 'frs-theme-preference';

function isThemePreference(value: string | null): value is ThemePreference {
  return value === 'system' || value === 'light' || value === 'dark';
}

export function readStoredTheme(): ThemePreference {
  try {
    if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') return 'system';
    const raw = window.localStorage.getItem(THEME_STORAGE_KEY);
    return isThemePreference(raw) ? raw : 'system';
  } catch {
    return 'system';
  }
}

export function saveStoredTheme(preference: ThemePreference): void {
  try {
    if (typeof window === 'undefined' || typeof window.localStorage === 'undefined') return;
    if (preference === 'system') {
      window.localStorage.removeItem(THEME_STORAGE_KEY);
    } else {
      window.localStorage.setItem(THEME_STORAGE_KEY, preference);
    }
  } catch {
    // 저장소 접근이 막힌 환경에서도 화면 동작은 유지한다.
  }
}

export function detectSystemTheme(): ResolvedTheme {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return 'light';
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

export function applyDocumentTheme(preference: ThemePreference, resolved: ResolvedTheme): void {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  if (preference === 'system') {
    root.removeAttribute('data-theme');
    root.style.colorScheme = 'light dark';
  } else {
    root.setAttribute('data-theme', resolved);
    root.style.colorScheme = resolved;
  }
}

export function useTheme() {
  const preference = ref<ThemePreference>(readStoredTheme());
  const systemTheme = ref<ResolvedTheme>(detectSystemTheme());

  const resolved = computed<ResolvedTheme>(() => (preference.value === 'system' ? systemTheme.value : preference.value));

  let media: MediaQueryList | null = null;
  const onMediaChange = (event: MediaQueryListEvent): void => {
    systemTheme.value = event.matches ? 'dark' : 'light';
  };

  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    media = window.matchMedia('(prefers-color-scheme: dark)');
    if (typeof media.addEventListener === 'function') {
      media.addEventListener('change', onMediaChange);
    }
  }

  watch(
    [preference, resolved],
    ([pref, res]) => {
      saveStoredTheme(pref);
      applyDocumentTheme(pref, res);
    },
    { immediate: true },
  );

  onBeforeUnmount(() => {
    if (media && typeof media.removeEventListener === 'function') {
      media.removeEventListener('change', onMediaChange);
    }
  });

  function setPreference(next: ThemePreference): void {
    preference.value = next;
  }

  return {
    preference,
    systemTheme,
    resolved,
    setPreference,
  };
}
