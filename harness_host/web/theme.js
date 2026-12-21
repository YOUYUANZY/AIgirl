// 经典脚本供宿主和沙箱页面复用。只接收配色，背景由宿主绘制。
(() => {
  const root = document.documentElement;
  const modes = new Map([["starfield", "dark"], ["pine", "dark"], ["mist", "light"], ["rose", "light"]]);
  const rgb = hex => hex.match(/../g).map(pair => parseInt(pair, 16));
  function luminance(value) {
    const [r, g, b] = value.map(channel => {
      const x = channel / 255;
      return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
    });
    return .2126 * r + .7152 * g + .0722 * b;
  }

  function apply({theme, accent} = {}, fallback = "dark") {
    if (!modes.has(theme)) theme = fallback === "light" ? "mist" : "starfield";
    const mode = modes.get(theme);
    root.dataset.theme = theme;
    root.dataset.mode = mode;
    if (!/^#[0-9a-f]{6}$/i.test(accent)) {
      for (const key of ["--ui-fill", "--ui-accent", "--ui-on-fill"]) root.style.removeProperty(key);
      return;
    }
    const channels = rgb(accent.slice(1));
    root.style.setProperty("--ui-fill", accent);
    root.style.setProperty("--ui-on-fill", luminance(channels) > .179 ? "#000000" : "#ffffff");
    // 单独调整文字用色，给选中底、半透明面板和图片透色留出对比度。
    const dark = mode === "dark";
    let ink = channels;
    for (let step = 1; step <= 20 && (dark ? luminance(ink) < .55 : luminance(ink) > .095); step++) {
      ink = channels.map(n => Math.round(n + ((dark ? 255 : 0) - n) * step / 20));
    }
    root.style.setProperty("--ui-accent", "rgb(" + ink.join(", ") + ")");
  }

  if (window === parent) window.HarnessTheme = {apply};
  else window.addEventListener("message", event => {
    if (event.source === parent && event.data?.type === "harness:context") {
      apply(event.data.appearance ?? {}, event.data.theme);
    }
  });
})();
