(() => {
  const status = document.querySelector('#status');
  const canvas = document.querySelector('#canvas');
  const talk = document.querySelector('#talk');
  const params = new URLSearchParams(location.search);
  const modelUrl = params.get('model');
  const vendorRoot = params.get('vendor');
  let model = null;
  let app = null;
  let scale = 1;
  let motionGroups = [];

  const setStatus = (message, error = false) => {
    status.textContent = message;
    status.style.background = error ? '#9b3f3fcc' : '#171a20cc';
    if (error && window.pywebview?.api?.report) {
      window.pywebview.api.report('error', message).catch(() => {});
    }
  };

  const command = (payload) => {
    if (!payload) return;
    if (payload.type === 'action' && model?.motion) {
      // Cubism models use different group names and often have fewer motions
      // than the default sprite set. Choose a real group/index at runtime.
      const preferred = payload.name === 'stay' ? ['Idle', 'idle', '待机'] : ['Use', 'TapBody', 'tap_body', '动作'];
      const group = preferred.find((name) => motionGroups.includes(name)) || motionGroups[0];
      const index = {
        click: 0,
        touch: 1,
        talk: 2,
        think: 3,
        happy: 4,
        eat: 5,
        sleep: 6,
        error: 7,
      }[payload.name] || 0;
      if (group) {
        const count = Number(model.internalModel?.motionManager?.definitions?.[group]?.length || 0);
        model.motion(group, count ? Math.min(index, count - 1) : index, 3);
      }
    } else if (payload.type === 'expression' && model?.expression) {
      model.expression(payload.name);
    } else if (payload.type === 'scale') {
      scale = Math.max(0.1, Math.min(3, Number(payload.value) || 1));
      model?.scale?.set(scale);
    } else if (payload.type === 'talk') {
      talk.textContent = payload.text || '';
      talk.hidden = !payload.text;
    } else if (payload.type === 'hide_talk') {
      talk.hidden = true;
    } else if (payload.type === 'position') {
      // The host window is moved by pywebview. Keep this command for future
      // embedded-window hosts and for models that expose a stage position.
      if (model && Number.isFinite(Number(payload.x)) && Number.isFinite(Number(payload.y))) {
        model.position.set(Number(payload.x), Number(payload.y));
      }
    }
  };
  window.oguriLive2d = { command };

  async function boot() {
    if (!modelUrl) {
      setStatus('未配置 Live2D 模型，请把模型放入 resources/live2d/model', true);
      return;
    }
    if (vendorRoot && !window.PIXI?.live2d?.Live2DModel) {
      await loadVendorScripts(vendorRoot);
    }
    if (!window.PIXI?.live2d?.Live2DModel) {
      setStatus('缺少 Live2D Web SDK 文件，请检查 resources/live2d/vendor', true);
      return;
    }
    if (!window.PIXI.utils?.isWebGLSupported?.()) {
      setStatus('当前 WebView2 未启用 WebGL，已回退到 Tk 桌宠', true);
      return;
    }
    try {
      app = new PIXI.Application({
        view: canvas,
        width: Math.max(1, innerWidth),
        height: Math.max(1, innerHeight),
        transparent: true,
        antialias: true,
      });
      model = await PIXI.live2d.Live2DModel.from(modelUrl, { autoInteract: true });
      motionGroups = Object.keys(model.internalModel?.motionManager?.definitions || {});
      model.anchor.set(0.5, 1);
      model.position.set(innerWidth / 2, innerHeight);
      model.scale.set(scale);
      app.stage.addChild(model);
      window.addEventListener('resize', () => {
        app.renderer.resize(Math.max(1, innerWidth), Math.max(1, innerHeight));
        model.position.set(innerWidth / 2, innerHeight);
      });
      setStatus('Live2D 已连接');
    } catch (error) {
      setStatus(`Live2D 加载失败：${error?.message || error}`, true);
      console.error(error);
    }
  }

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = src;
      script.onload = resolve;
      script.onerror = () => reject(new Error(`无法加载 ${src}`));
      document.head.appendChild(script);
    });
  }

  async function loadVendorScripts(root) {
    for (const file of ['pixi.min.js', 'live2d.min.js', 'live2dcubismcore.min.js', 'index.min.js']) {
      await loadScript(`${root}/${file}`);
    }
  }

  boot().catch((error) => {
    setStatus(`Live2D 初始化失败：${error?.message || error}`, true);
    console.error(error);
  });
})();
