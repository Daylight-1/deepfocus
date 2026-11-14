/* 环境音：用 WebAudio 合成，不需要任何音频文件
 *
 * 从 legacy 的 Audio2 移植：白噪声 + 滤波器造出雨声/风声/低频嗡鸣。
 * 注意：浏览器要求用户手势后才能启动 AudioContext，所以第一次 set() 由点击触发。
 */

export const SOUNDS = [
  { k: 'rain', n: '雨声', tag: '合成' },
  { k: 'wind', n: '风声', tag: '合成' },
  { k: 'hush', n: '低频嗡鸣', tag: '合成' },
  { k: 'none', n: '静音', tag: '—' },
];

export const audio = {
  ctx: null,
  master: null,
  noise: null,
  nodes: [],
  current: 'none',
  vol: 35,

  init() {
    if (this.ctx) return;
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    this.ctx = new AC();
    this.master = this.ctx.createGain();
    this.master.gain.value = 0;
    this.master.connect(this.ctx.destination);
    const sr = this.ctx.sampleRate;
    const len = sr * 2;
    const buf = this.ctx.createBuffer(1, len, sr);
    const d = buf.getChannelData(0);
    for (let i = 0; i < len; i++) d[i] = Math.random() * 2 - 1;
    this.noise = buf;
  },

  stopNodes() {
    this.nodes.forEach((n) => {
      try { n.stop && n.stop(); } catch (e) {}
    });
    this.nodes = [];
  },

  set(kind) {
    this.init();
    if (!this.ctx) return;
    this.ctx.resume();
    this.stopNodes();
    this.current = kind;

    if (kind === 'none') {
      this.fade(0);
      return;
    }

    const t = this.ctx.currentTime;
    const g = this.ctx.createGain();
    g.gain.value = 0;
    g.connect(this.master);

    if (kind === 'rain') {
      const src = this.ctx.createBufferSource();
      src.buffer = this.noise;
      src.loop = true;
      const hp = this.ctx.createBiquadFilter();
      hp.type = 'highpass';
      hp.frequency.value = 800;
      const lp = this.ctx.createBiquadFilter();
      lp.type = 'lowpass';
      lp.frequency.value = 6200;
      const lfo = this.ctx.createOscillator();
      lfo.frequency.value = 0.12;
      const lg = this.ctx.createGain();
      lg.gain.value = 900;
      lfo.connect(lg);
      lg.connect(lp.frequency);
      src.connect(hp);
      hp.connect(lp);
      lp.connect(g);
      src.start(t);
      lfo.start(t);
      this.nodes.push(src, lfo);
    } else if (kind === 'wind') {
      const src = this.ctx.createBufferSource();
      src.buffer = this.noise;
      src.loop = true;
      const bp = this.ctx.createBiquadFilter();
      bp.type = 'bandpass';
      bp.frequency.value = 430;
      bp.Q.value = 1.4;
      const lfo = this.ctx.createOscillator();
      lfo.frequency.value = 0.07;
      const lg = this.ctx.createGain();
      lg.gain.value = 260;
      lfo.connect(lg);
      lg.connect(bp.frequency);
      src.connect(bp);
      bp.connect(g);
      src.start(t);
      lfo.start(t);
      this.nodes.push(src, lfo);
    } else if (kind === 'hush') {
      const o1 = this.ctx.createOscillator();
      o1.type = 'sine';
      o1.frequency.value = 68;
      const o2 = this.ctx.createOscillator();
      o2.type = 'sine';
      o2.frequency.value = 68.7;
      const lp = this.ctx.createBiquadFilter();
      lp.type = 'lowpass';
      lp.frequency.value = 220;
      o1.connect(lp);
      o2.connect(lp);
      lp.connect(g);
      o1.start(t);
      o2.start(t);
      this.nodes.push(o1, o2);
    }

    g.gain.setValueAtTime(0.001, t);
    g.gain.linearRampToValueAtTime(1, t + 1.2);
    this.fade(1);
  },

  fade(to) {
    if (!this.ctx || !this.master) return;
    const t = this.ctx.currentTime;
    this.master.gain.cancelScheduledValues(t);
    this.master.gain.setValueAtTime(this.master.gain.value, t);
    this.master.gain.linearRampToValueAtTime(to * (this.vol / 100), t + 0.45);
  },

  setVol(v) {
    this.vol = v;
    if (this.ctx && this.master) this.fade(this.current === 'none' ? 0 : 1);
  },
};
