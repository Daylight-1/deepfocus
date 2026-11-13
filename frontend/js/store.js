/* DeepFocus · 前端数据层（唯一的存储入口）
 *
 * 为什么要这一层：页面代码不该直接碰 localStorage。
 * 以后接后端时，只要把这里的实现换成 fetch，页面代码一行都不用改。
 *
 * 两类数据：
 *   - 业务数据（空间 / 对话 / 当前选中空间）：接后端后由服务端持有
 *   - 界面偏好（主题 / 音效 / 音量）：永远留在本地
 */
(function (global) {
  'use strict';

  var KEYS = {
    spaces: 'df.spaces',
    convs: 'df.convs',
    space: 'df.space',
    scene: 'df.scene',
    sound: 'df.sound',
    vol: 'df.vol'
  };

  function readJSON(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      return raw == null ? fallback : JSON.parse(raw);
    } catch (e) {
      return fallback;
    }
  }

  function writeJSON(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) {}
  }

  function readText(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      return raw == null ? fallback : raw;
    } catch (e) {
      return fallback;
    }
  }

  function writeText(key, value) {
    try { localStorage.setItem(key, value); } catch (e) {}
  }

  global.DFStore = {
    /* ── 业务数据 ── */
    getSpaces: function () { return readJSON(KEYS.spaces, null); },
    setSpaces: function (list) { writeJSON(KEYS.spaces, list); },

    getConvs: function () { return readJSON(KEYS.convs, null); },
    setConvs: function (map) { writeJSON(KEYS.convs, map); },

    getSelectedSpace: function () { return readText(KEYS.space, null); },
    setSelectedSpace: function (name) { writeText(KEYS.space, name); },

    /* ── 界面偏好 ── */
    getScene: function () { return readText(KEYS.scene, null); },
    setScene: function (k) { writeText(KEYS.scene, k); },

    getSound: function () { return readText(KEYS.sound, null); },
    setSound: function (k) { writeText(KEYS.sound, k); },

    getVol: function () { return readText(KEYS.vol, null); },
    setVol: function (v) { writeText(KEYS.vol, v); }
  };
})(window);
