<script setup>
/* 登录 / 注册（2026-11-26 v2）
 * 一个页面一个开关；没有 vue-router，页面切换靠 App.vue 的 hash 映射。
 * 注册接口默认关闭（ALLOW_SIGNUP=false → 403），错误文案直接用后端原文。
 */
import { computed, ref } from 'vue';
import { authApi } from '../api/index';
import { setToken } from '../api/token';

const emit = defineEmits(['success']);

const MODE_LOGIN = 'login';
const MODE_REGISTER = 'register';
const PASSWORD_MIN = 8;

const mode = ref(MODE_LOGIN);
const username = ref('');
const password = ref('');
const loading = ref(false);
const error = ref('');

const isRegister = computed(() => mode.value === MODE_REGISTER);
const passwordTooShort = computed(
  () => isRegister.value && password.value.length > 0 && password.value.length < PASSWORD_MIN,
);
const disabled = computed(
  () =>
    loading.value ||
    !username.value ||
    !password.value ||
    (isRegister.value && password.value.length < PASSWORD_MIN),
);

function switchMode() {
  if (loading.value) return;
  mode.value = isRegister.value ? MODE_LOGIN : MODE_REGISTER;
  error.value = '';
}

async function submit() {
  if (disabled.value) return;
  error.value = '';
  loading.value = true;
  try {
    const api = isRegister.value ? authApi.register : authApi.login;
    const res = await api(username.value.trim(), password.value);
    setToken(res.access_token);
    emit('success', res.user);
  } catch (e) {
    error.value = (e && e.message) || (isRegister.value ? '注册失败，请稍后再试' : '登录失败，请稍后再试');
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div class="login">
    <div class="lg-brand">
      <span class="lg-mark">DF</span>
      <span class="lg-name">Deep<b>Focus</b></span>
      <span class="lg-ver">v0.1</span>
    </div>

    <form class="lg-card" @submit.prevent="submit">
      <h1 class="lg-title">{{ isRegister ? '开一个新账号' : '欢迎回来' }}</h1>
      <p class="lg-sub">
        {{ isRegister ? '账号之间数据完全隔离，自己用自己的学习空间' : '用一个账号进入你的学习空间' }}
      </p>

      <label class="lg-field">
        <span>用户名</span>
        <input
          v-model="username"
          autocomplete="username"
          autocapitalize="off"
          spellcheck="false"
          maxlength="32"
          :disabled="loading"
          placeholder="请输入用户名"
        />
      </label>

      <label class="lg-field">
        <span>密码</span>
        <input
          v-model="password"
          type="password"
          :autocomplete="isRegister ? 'new-password' : 'current-password'"
          :disabled="loading"
          placeholder="请输入密码"
        />
      </label>

      <p v-if="passwordTooShort" class="lg-hint">密码至少 {{ PASSWORD_MIN }} 位</p>
      <p v-if="error" class="lg-err" role="alert">{{ error }}</p>

      <button class="lg-go" type="submit" :disabled="disabled">
        {{ loading ? '处理中…' : isRegister ? '注册并进入' : '登录' }}
      </button>

      <button class="lg-switch" type="button" :disabled="loading" @click="switchMode">
        {{ isRegister ? '已有账号？去登录' : '还没有账号？注册' }}
      </button>
    </form>

    <p class="lg-foot">登录凭证 120 分钟后过期，过期后会回到这里</p>
  </div>
</template>

<style scoped>
.login {
  position: fixed;
  inset: 0;
  z-index: 50;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 22px;
  padding: 32px 20px;
  background:
    radial-gradient(900px 600px at 18% 0%, rgba(230, 226, 255, 0.55), transparent 62%),
    radial-gradient(800px 520px at 86% 12%, rgba(217, 236, 251, 0.5), transparent 60%);
}

.lg-brand { display: flex; align-items: center; gap: 10px; }
.lg-mark {
  width: 34px; height: 34px; border-radius: 11px;
  background: var(--accent-solid); color: var(--ink-invert);
  display: inline-flex; align-items: center; justify-content: center;
  font-size: 12px; font-weight: 700; letter-spacing: 0.02em;
}
.lg-name { font-size: 15px; font-weight: 550; letter-spacing: -0.01em; }
.lg-name b { font-weight: 700; }
.lg-ver { font-size: 10.5px; color: var(--ink-3); }

.lg-card {
  width: min(392px, 100%);
  display: flex; flex-direction: column; gap: 14px;
  padding: 30px 28px 24px;
  border-radius: var(--r-xl);
  background: rgba(255, 255, 255, 0.78);
  border: 1px solid var(--glass-border);
  box-shadow: var(--shadow-layer);
  backdrop-filter: blur(28px) saturate(150%);
}
html[data-scene="dark"] .lg-card { background: rgba(30, 33, 40, 0.86); }

.lg-title { font-size: 21px; font-weight: 600; letter-spacing: -0.025em; }
.lg-sub { font-size: 12.5px; color: var(--ink-3); margin-top: -8px; line-height: 1.7; }

.lg-field { display: flex; flex-direction: column; gap: 6px; }
.lg-field span { font-size: 11.5px; color: var(--ink-3); }
.lg-field input {
  height: 42px; padding: 0 14px;
  border-radius: var(--r-md);
  border: 1px solid var(--glass-line);
  background: rgba(255, 255, 255, 0.74);
  color: var(--ink); font-size: 13.5px;
  transition: border-color 160ms, box-shadow 160ms;
}
html[data-scene="dark"] .lg-field input { background: rgba(255, 255, 255, 0.06); }
.lg-field input:focus {
  outline: none; border-color: rgba(20, 22, 26, 0.3);
  box-shadow: 0 0 0 4px rgba(20, 22, 26, 0.06);
}

.lg-hint { font-size: 11.5px; color: #b7791f; }
.lg-err { font-size: 12px; color: var(--danger); }

.lg-go {
  height: 44px; margin-top: 4px;
  border-radius: var(--r-pill);
  border: 1px solid transparent;
  background: var(--accent-solid);
  color: var(--ink-invert);
  font-size: 13.5px; font-weight: 550; cursor: pointer;
  transition: transform 100ms ease, background 160ms ease;
}
.lg-go:hover:not(:disabled) { background: var(--accent-solid-2); }
.lg-go:active:not(:disabled) { transform: translateY(1px); }
.lg-go:disabled { opacity: 0.45; cursor: not-allowed; }

.lg-switch {
  height: 34px; border: none; background: transparent;
  color: var(--ink-3); font-size: 12.5px; cursor: pointer;
}
.lg-switch:hover { color: var(--ink); }

.lg-foot { font-size: 11px; color: var(--ink-3); opacity: 0.8; }
</style>