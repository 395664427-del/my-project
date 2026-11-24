/**
 * Video Arts · 60s 颠覆级 Free-Motion 全息演示引擎 (v2.0)
 * 核心特性：
 * 1. 精确对齐 61.29s 神经网络甜美女声 + 赛博母带混音轨 (master_audio.mp3)
 * 2. 3D 鼠标视差自由运镜舞台 (Camera Rig) + 768维语义星云连线粒子场
 * 3. 第3幕与第4幕自动同步播放真实 AR 标注视频 (摩托车碰撞/抛洒物/逆行/371车流统计)
 * 4. 支持一键切换内置两套零机械感甜美女声 (Kokoro 灵动甜美女声 / Qwen3-TTS Vivian 温柔甜美女声) 或直连 Fish Audio API
 */

const SHOWCASE_DATA = [
  {
    act: 1,
    title: "档位悖论",
    title_en: "The Overthinking Trap",
    start: 0.0,
    end: 13.50,
    zh: "给AI开最高思考档位，就能看懂监控里的突发事故吗？恰恰相反！实测表明，模型档位开得越高，越容易想太多：两车影子一叠，就虚构惨烈车祸；多花两倍半的钱，换来的却是满屏幻觉！",
    en: "Does cranking AI thinking to xhigh catch real crashes? The opposite! Overthinking models hallucinate collisions from mere shadow overlaps—costing 2.5x more for false alarms."
  },
  {
    act: 2,
    title: "降维破局",
    title_en: "A0–A4 & P0–P6 Engine",
    start: 13.50,
    end: 26.80,
    zh: "Video Arts，彻底终结盲目堆算力！独创A0到A4自适应路由，与P0到P6六阶引擎。平时用零Token免费运动信号全天候巡航，只在毫秒级突变瞬间，精准唤醒高阶视觉审问。",
    en: "Video Arts ends brute-force waste! A0–A4 routing and P0–P6 pipeline scan 24/7 with zero-token motion signals, waking deep vision only at millisecond anomalies."
  },
  {
    act: 3,
    title: "物理铁证",
    title_en: "Overlap ≠ Contact",
    start: 26.80,
    end: 38.87,
    zh: "框的重叠，绝不等于物理接触！我们用多目标时空轨迹追踪，再以像素级掩码死磕真实间隙。间隙等于零点零像素，持续接触一秒七五，铁证如山，零幻觉确认！",
    en: "Bounding box overlap is NOT physical contact! D-FINE, ByteTrack, and GrabCut pixel-masks measure exact clearance: Gap 0.0px, 1.75s contact—zero-hallucination forensic proof!"
  },
  {
    act: 4,
    title: "全域实战",
    title_en: "Full-Stack Showcase",
    start: 38.87,
    end: 53.32,
    zh: "看，这就是硬核实战：高速抛洒物七秒极速锁定；暗夜逆行二十秒轨迹闭环；道口三百七十一条车流轨迹、一百三十二次驻车毫秒级入账；更有七百六十八维跨模态星云，一句话秒级召回真相！",
    en: "Real-world mastery: highway debris locked in 7s; night wrong-way closed in 20s; 371 trajectories & 132 stops ledgered; plus 768-D omnimodal search locating truth in seconds!"
  },
  {
    act: 5,
    title: "终章",
    title_en: "Every Frame, Accounted For",
    start: 53.32,
    end: 61.29,
    zh: "不烧冤枉钱，不编假故事。全链路可寻、可审、可信。Video Arts，赋予每一路摄像头看懂世界的心智！",
    en: "No wasted tokens. No fabricated stories. Fully addressable, auditable, and trustworthy. Video Arts: giving every camera the mind to understand our world!"
  }
];

class PanoptesShowcaseEngine {
  constructor() {
    this.totalDuration = 61.29;
    this.currentTime = 0.0;
    this.isPlaying = false;
    this.isMutedBgm = false;
    this.isMutedVoice = false;
    this.currentActIndex = 0;
    this.lastFrameTimestamp = 0;

    // DOM Elements
    this.canvas = document.getElementById("motion-canvas");
    this.ctx = this.canvas.getContext("2d");
    this.cameraRig = document.getElementById("camera-rig");
    this.playBtn = document.getElementById("play-trigger-btn");
    this.progressFill = document.getElementById("progress-fill");
    this.timeReadout = document.getElementById("time-readout");
    this.subZh = document.getElementById("sub-zh");
    this.subEn = document.getElementById("sub-en");
    this.stepperItems = document.querySelectorAll(".step-chip");
    this.sceneContainers = document.querySelectorAll(".scene-container");
    this.waveBars = document.querySelectorAll(".wave-bar");

    // Live Videos inside Act 3 & Act 4
    this.liveVideos = [
      document.getElementById("vid-act3-moto"),
      document.getElementById("vid-act4-debris"),
      document.getElementById("vid-act4-wrongway"),
      document.getElementById("vid-act4-stats")
    ].filter(Boolean);

    // Master Audio Track (Neural Sweet Female + Sci-Fi BGM & SFX)
    this.voiceAudio = new Audio("assets/audio/master_audio.mp3");
    this.voiceAudio.preload = "auto";

    // Web Audio API for interactive UI feedback
    this.audioCtx = null;
    this.synthMasterGain = null;
    this.mediaRecorder = null;
    this.recordedChunks = [];
    this.isRecording = false;

    // 3D Starfield & Semantic Constellation Particles
    this.particles = [];
    this.initCanvasAndParticles();
    this.bindEvents();
    this.updateSceneState(0);
    this.updateTimeDisplay();
  }

  initCanvasAndParticles() {
    const resize = () => {
      this.canvas.width = window.innerWidth;
      this.canvas.height = window.innerHeight;
    };
    window.addEventListener("resize", resize);
    resize();

    const count = 140;
    for (let i = 0; i < count; i++) {
      this.particles.push({
        x: (Math.random() - 0.5) * this.canvas.width * 1.6,
        y: (Math.random() - 0.5) * this.canvas.height * 1.6,
        z: Math.random() * 1000 + 20,
        size: Math.random() * 2.2 + 0.8,
        color: Math.random() > 0.35 ? "rgba(0, 240, 255," : "rgba(255, 230, 0,"
      });
    }
  }

  ensureAudioContext() {
    if (!this.audioCtx) {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      this.audioCtx = new AudioContext();
      this.synthMasterGain = this.audioCtx.createGain();
      this.synthMasterGain.gain.setValueAtTime(0.35, this.audioCtx.currentTime);
      this.synthMasterGain.connect(this.audioCtx.destination);
    }
    if (this.audioCtx.state === "suspended") {
      this.audioCtx.resume();
    }
  }

  playImpactSfx() {
    if (!this.audioCtx || this.isMutedBgm) return;
    const now = this.audioCtx.currentTime;
    const osc = this.audioCtx.createOscillator();
    const gain = this.audioCtx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(130, now);
    osc.frequency.exponentialRampToValueAtTime(34, now + 0.45);
    gain.gain.setValueAtTime(0.4, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.55);
    osc.connect(gain);
    gain.connect(this.synthMasterGain);
    osc.start(now);
    osc.stop(now + 0.55);
  }

  bindEvents() {
    this.playBtn.addEventListener("click", () => this.togglePlay());

    // 3D Free-Motion Mouse Parallax on Camera Rig
    window.addEventListener("mousemove", (e) => {
      if (!this.cameraRig) return;
      const nx = (e.clientX / window.innerWidth - 0.5) * 2;
      const ny = (e.clientY / window.innerHeight - 0.5) * 2;
      this.cameraRig.style.transform = `rotateY(${nx * 3.2}deg) rotateX(${-ny * 2.4}deg)`;
    });

    // Timeline Scrub
    const track = document.getElementById("progress-track");
    track.addEventListener("click", (e) => {
      const rect = track.getBoundingClientRect();
      const pos = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      this.seekTo(pos * this.totalDuration);
    });

    // Chapter Stepper
    this.stepperItems.forEach((chip) => {
      chip.addEventListener("click", () => {
        const actNum = parseInt(chip.getAttribute("data-act"), 10);
        const item = SHOWCASE_DATA.find((d) => d.act === actNum);
        if (item) this.seekTo(item.start);
      });
    });

    // Sound Toggle
    document.getElementById("btn-toggle-bgm").addEventListener("click", (e) => {
      this.isMutedBgm = !this.isMutedBgm;
      e.currentTarget.classList.toggle("active", !this.isMutedBgm);
      e.currentTarget.innerHTML = this.isMutedBgm ? "🔇 音效关" : "🔊 音效开";
    });

    // Voice Toggle
    document.getElementById("btn-toggle-voice").addEventListener("click", (e) => {
      this.isMutedVoice = !this.isMutedVoice;
      this.voiceAudio.muted = this.isMutedVoice;
      e.currentTarget.classList.toggle("active", !this.isMutedVoice);
      e.currentTarget.innerHTML = this.isMutedVoice ? "🔇 配音关" : "🌸 配音开";
    });

    // Fullscreen
    document.getElementById("btn-fullscreen").addEventListener("click", () => {
      if (!document.fullscreenElement) {
        document.documentElement.requestFullscreen().catch(() => {});
      } else {
        document.exitFullscreen().catch(() => {});
      }
    });

    // Record Stage
    document.getElementById("btn-record-export").addEventListener("click", () => {
      this.toggleVideoRecording();
    });

    // Voice Modal
    const modal = document.getElementById("fish-settings-modal");
    document.getElementById("btn-fish-config").addEventListener("click", () => modal.classList.add("open"));
    document.getElementById("btn-close-modal").addEventListener("click", () => modal.classList.remove("open"));
    modal.addEventListener("click", (e) => {
      if (e.target === modal) modal.classList.remove("open");
    });

    document.querySelectorAll(".voice-option-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".voice-option-btn").forEach((b) => b.classList.remove("selected"));
        btn.classList.add("selected");
      });
    });

    document.getElementById("btn-save-fish-key").addEventListener("click", () => {
      const apiKey = document.getElementById("fish-api-key-input").value.trim();
      const statusEl = document.getElementById("fish-test-status");
      const selectedBtn = document.querySelector(".voice-option-btn.selected");
      const trackUrl = selectedBtn ? selectedBtn.getAttribute("data-track") : "assets/audio/master_audio.mp3";

      if (!apiKey) {
        this.voiceAudio.src = trackUrl;
        this.voiceAudio.load();
        statusEl.innerHTML = `✅ 已切换至内置神经网络甜美女声 (${trackUrl.split("/").pop()})！正在播放预览...`;
        statusEl.style.color = "#00FF88";
        this.seekTo(0);
        this.play();
        return;
      }

      statusEl.innerHTML = "⏳ 正在连接 Fish Audio 官方 s2.1-pro 甜美女声网关...";
      statusEl.style.color = "var(--cyber-cyan)";
      fetch("https://api.fish.audio/v1/tts", {
        method: "POST",
        headers: {
          "Authorization": `Bearer ${apiKey}`,
          "Content-Type": "application/json"
        },
        body: JSON.stringify({
          text: "你好呀！Video Arts，拒绝大模型幻觉，让每一帧画面都开口说话！",
          format: "mp3",
          model: "s2.1-pro",
          reference_id: selectedBtn ? selectedBtn.getAttribute("data-id") : "7f92f8afb8ec43bf81429cc1c9199cb1"
        })
      })
        .then(async (res) => {
          if (res.ok) {
            const blob = await res.blob();
            const audioUrl = URL.createObjectURL(blob);
            new Audio(audioUrl).play();
            statusEl.innerHTML = "✅ Fish Audio s2.1-pro 实时合成成功！";
            statusEl.style.color = "#00FF88";
          } else {
            statusEl.innerHTML = `⚠️ Fish API 返回 (${res.status})，已自动启用本地神经网络甜美女声。`;
            statusEl.style.color = "var(--douyin-yellow)";
          }
        })
        .catch(() => {
          statusEl.innerHTML = `⚠️ 已自动启用内置神经网络甜美女声。`;
          statusEl.style.color = "var(--douyin-yellow)";
        });
    });

    window.addEventListener("keydown", (e) => {
      if (e.code === "Space" && e.target.tagName !== "INPUT") {
        e.preventDefault();
        this.togglePlay();
      } else if (e.code === "ArrowRight") {
        this.seekTo(Math.min(this.totalDuration, this.currentTime + 5));
      } else if (e.code === "ArrowLeft") {
        this.seekTo(Math.max(0, this.currentTime - 5));
      } else if (e.code === "KeyF") {
        document.getElementById("btn-fullscreen").click();
      }
    });

    requestAnimationFrame((ts) => this.renderLoop(ts));
  }

  togglePlay() {
    this.ensureAudioContext();
    if (this.isPlaying) this.pause();
    else this.play();
  }

  play() {
    this.isPlaying = true;
    this.playBtn.innerHTML = `
      <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor">
        <path d="M6 19h4V5H6v14zm8-14v14h4V5h-4z"/>
      </svg>`;
    this.voiceAudio.currentTime = Math.min(this.currentTime, this.voiceAudio.duration || this.totalDuration);
    this.voiceAudio.play().catch(() => {});
    this.liveVideos.forEach((v) => v.play().catch(() => {}));
    this.playImpactSfx();
  }

  pause() {
    this.isPlaying = false;
    this.playBtn.innerHTML = `
      <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" style="margin-left: 2px;">
        <path d="M8 5v14l11-7z"/>
      </svg>`;
    this.voiceAudio.pause();
  }

  seekTo(seconds) {
    this.currentTime = Math.max(0, Math.min(this.totalDuration, seconds));
    if (!isNaN(this.voiceAudio.duration)) {
      this.voiceAudio.currentTime = Math.min(this.currentTime, this.voiceAudio.duration);
    }
    this.updateTimeDisplay();
    this.checkCurrentAct(true);
  }

  renderLoop(timestamp) {
    if (!this.lastFrameTimestamp) this.lastFrameTimestamp = timestamp;
    const delta = (timestamp - this.lastFrameTimestamp) / 1000;
    this.lastFrameTimestamp = timestamp;

    if (this.isPlaying) {
      if (!this.voiceAudio.paused) {
        this.currentTime = this.voiceAudio.currentTime;
      } else {
        this.currentTime += delta;
      }
      if (this.currentTime >= this.totalDuration) {
        this.currentTime = this.totalDuration;
        this.pause();
      }
      this.updateTimeDisplay();
      this.checkCurrentAct(false);
      this.animateDynamicTelemetry();
      this.animateWaveVisualizer();
    }

    this.drawCanvas(delta);
    requestAnimationFrame((ts) => this.renderLoop(ts));
  }

  animateDynamicTelemetry() {
    // Act 1 burning token counter animation
    if (this.currentActIndex === 0) {
      const tokenEl = document.getElementById("token-counter");
      if (tokenEl) {
        const val = (140 + (this.currentTime * 19.5) % 260).toFixed(2);
        tokenEl.innerText = `$${val}`;
      }
    }
  }

  checkCurrentAct(force) {
    const actIndex = SHOWCASE_DATA.findIndex(
      (d) => this.currentTime >= d.start && this.currentTime < d.end
    );
    const resolvedIndex = actIndex !== -1 ? actIndex : SHOWCASE_DATA.length - 1;

    if (resolvedIndex !== this.currentActIndex || force) {
      this.currentActIndex = resolvedIndex;
      this.updateSceneState(resolvedIndex);
      this.playImpactSfx();
    }
  }

  updateSceneState(index) {
    const data = SHOWCASE_DATA[index];
    if (!data) return;

    this.stepperItems.forEach((chip, i) => {
      chip.classList.toggle("active", i === index);
    });

    this.sceneContainers.forEach((scene, i) => {
      scene.classList.remove("active", "exit-up");
      if (i === index) {
        scene.classList.add("active");
      } else if (i < index) {
        scene.classList.add("exit-up");
      }
    });

    // Play embedded real videos smoothly when entering Act 3 or Act 4
    this.liveVideos.forEach((v) => {
      v.play().catch(() => {});
    });

    this.subZh.innerText = data.zh;
    this.subEn.innerText = data.en;
  }

  updateTimeDisplay() {
    const pct = Math.min(100, (this.currentTime / this.totalDuration) * 100);
    this.progressFill.style.width = `${pct}%`;

    const curM = Math.floor(this.currentTime / 60);
    const curS = Math.floor(this.currentTime % 60);
    const totM = Math.floor(this.totalDuration / 60);
    const totS = Math.floor(this.totalDuration % 60);
    const pad = (n) => (n < 10 ? "0" + n : n);
    this.timeReadout.innerText = `${pad(curM)}:${pad(curS)} / ${pad(totM)}:${pad(totS)}`;
  }

  animateWaveVisualizer() {
    this.waveBars.forEach((bar, idx) => {
      const h = 5 + Math.abs(Math.sin(this.currentTime * 10 + idx * 1.1)) * 15;
      bar.style.height = `${h}px`;
    });
  }

  drawCanvas(delta) {
    const ctx = this.ctx;
    const w = this.canvas.width;
    const h = this.canvas.height;
    ctx.clearRect(0, 0, w, h);

    const cx = w / 2;
    const cy = h / 2;
    const speed = this.isPlaying ? 260 : 55;

    const screenPts = [];
    for (let i = 0; i < this.particles.length; i++) {
      const p = this.particles[i];
      p.z -= speed * delta;
      if (p.z <= 10) {
        p.z = 1000;
        p.x = (Math.random() - 0.5) * w * 1.6;
        p.y = (Math.random() - 0.5) * h * 1.6;
      }

      const k = 420 / p.z;
      const px = p.x * k + cx;
      const py = p.y * k + cy;

      if (px >= 0 && px <= w && py >= 0 && py <= h) {
        const alpha = Math.min(0.85, (1000 - p.z) / 800);
        ctx.fillStyle = p.color + alpha + ")";
        ctx.beginPath();
        ctx.arc(px, py, p.size * k, 0, Math.PI * 2);
        ctx.fill();
        if (this.currentActIndex >= 3 && screenPts.length < 35) {
          screenPts.push({ x: px, y: py, alpha });
        }
      }
    }

    // Draw 768D Semantic Constellation Lines during Act 4 & Act 5
    if (screenPts.length > 2) {
      ctx.strokeStyle = "rgba(0, 240, 255, 0.12)";
      ctx.lineWidth = 1;
      for (let i = 0; i < screenPts.length; i++) {
        for (let j = i + 1; j < screenPts.length; j++) {
          const dx = screenPts[i].x - screenPts[j].x;
          const dy = screenPts[i].y - screenPts[j].y;
          if (dx * dx + dy * dy < 26000) {
            ctx.beginPath();
            ctx.moveTo(screenPts[i].x, screenPts[i].y);
            ctx.lineTo(screenPts[j].x, screenPts[j].y);
            ctx.stroke();
          }
        }
      }
    }
  }

  toggleVideoRecording() {
    const recordBtn = document.getElementById("btn-record-export");
    if (this.isRecording) {
      this.mediaRecorder.stop();
      this.isRecording = false;
      recordBtn.innerHTML = "⏺ 录制舞台";
      recordBtn.classList.remove("active");
    } else {
      this.seekTo(0);
      this.recordedChunks = [];
      const stream = this.canvas.captureStream(30);
      this.mediaRecorder = new MediaRecorder(stream);
      this.mediaRecorder.ondataavailable = (e) => {
        if (e.data.size > 0) this.recordedChunks.push(e.data);
      };
      this.mediaRecorder.onstop = () => {
        const blob = new Blob(this.recordedChunks, { type: "video/webm" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `Video_Arts_Showcase_${Date.now()}.webm`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      };
      this.mediaRecorder.start();
      this.isRecording = true;
      recordBtn.innerHTML = "🔴 录制中...";
      recordBtn.classList.add("active");
      this.play();
    }
  }
}

document.addEventListener("DOMContentLoaded", () => {
  window.panoptesEngine = new PanoptesShowcaseEngine();
});
