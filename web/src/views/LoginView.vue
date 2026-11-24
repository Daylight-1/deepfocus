<script setup>
/* 登录 / 注册 同一个页面，一个开关切换。
 *
 * 为什么不做成两个页面或路由：项目没有 vue-router，页面切换是
 * App.vue 里的 VIEWS 映射 + hash。为登录页引入路由库会和现有逻辑打架。
 *
 * 注册接口默认是关的（后端 ALLOW_SIGNUP=false → 403 FORBIDDEN），
 * 这时点注册会看到"注册已关闭"，这是后端给的原文，不做前端猜测。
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
    // 后端文案就是给人看的（用户名或密码错误 / 用户名已存在 / 注册已关闭），直接用
    error.value = (e && e.message) || (isRegister.value ? '注册失败，请稍后再试' : '登录失败，请稍后再试');
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div class="login">
    <div class="login__brand">
      <span class="login__dot"></span>Deep<b>Focus</b>
      <span class="login__ver">v0.1 · 学习工作台</span>
    </div>

    <form class="login__card" @submit.prevent="submit">
      <h1 class="login__title">{{ isRegister ? '注册' : '登录' }}</h1>
      <p class="login__sub">
        {{ isRegister ? '开一个新账号，数据各自独立' : '用一个账号进入你的学习空间' }}
      </p>

      <label class="login__field">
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

      <label class="login__field">
        <span>密码</span>
        <input
          v-model="password"
          type="password"
          :autocomplete="isRegister ? 'new-password' : 'current-password'"
          :disabled="loading"
          placeholder="请输入密码"
        />
      </label>

      <p v-if="passwordTooShort" class="login__hint">密码至少 {{ PASSWORD_MIN }} 位</p>
      <p v-if="error" class="login__err" role="alert">{{ error }}</p>

      <button class="btn-sticker login__go" type="submit" :disabled="disabled">
        {{ loading ? '处理中…' : isRegister ? '注册并进入' : '登录' }}
      </button>

      <button class="login__switch" type="button" :disabled="loading" @click="switchMode">
        {{ isRegister ? '已有账号？去登录' : '还没有账号？注册' }}
      </button>
    </form>

    <p class="login__foot">登录凭证 120 分钟后过期，过期后会回到这里</p>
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
  gap: 26px;
  padding: 32px 20px;
  background: var(--background);
  color: var(--foreground);
  font-family: var(--font-sans);
}

.login__brand {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  letter-spacing: 0.02em;
}
.login__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--sp-acc, #3f7a52);
  box-shadow: 0 0 10px var(--sp-acc-glow, rgba(63, 122, 82, 0.35));
}
.login__brand b {
  color: var(--sp-acc, #3f7a52);
}
.login__ver {
  margin-left: 4px;
  font-size: 11px;
  color: var(--dim);
  letter-spacing: 0.04em;
}

.login__card {
  width: min(380px, 100%);
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 26px 24px 22px;
  border-radius: 18px;
  border: 1px solid var(--glass-border);
  background: var(--glass);
  backdrop-filter: blur(16px);
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.12);
}

.login__title {
  margin: 0;
  font-size: 21px;
  font-weight: 700;
  color: var(--text-title);
}
.login__sub {
  margin: -8px 0 4px;
  font-size: 12.5px;
  color: var(--dim);
}

.login__field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.login__field span {
  font-size: 12px;
  color: var(--text-field-label);
}
.login__field input {
  height: 42px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid var(--input-border);
  background: var(--input);
  color: var(--foreground);
  font: inherit;
  font-size: 13.5px;
  outline: none;
  transition: border-color 0.18s, box-shadow 0.18s;
}
.login__field input::placeholder {
  color: var(--dim);
}
.login__field input:focus {
  border-color: color-mix(in srgb, var(--sp-acc, #3f7a52) 55%, transparent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--sp-acc, #3f7a52) 15%, transparent);
}
.login__field input:disabled {
  opacity: 0.6;
}

.login__hint {
  margin: 0;
  font-size: 12px;
  color: var(--dim);
}
.login__err {
  margin: 0;
  font-size: 12.5px;
  color: #d4574e;
}

.login__go {
  width: 100%;
  margin-top: 4px;
}

.login__switch {
  align-self: center;
  margin-top: 2px;
  padding: 4px 6px;
  border: 0;
  background: none;
  color: var(--sp-acc, #3f7a52);
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
}
.login__switch:hover {
  text-decoration: underline;
}
.login__switch:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.login__foot {
  margin: 0;
  font-size: 11.5px;
  color: var(--dim);
}
</style>