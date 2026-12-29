// The pages read fully without this file. It adds the moving hero, recordings, filters and the picker.
(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const el = (tag, props = {}, ...children) => {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children);
    return node;
  };
  const mark = (ok) => {
    const node = el("span", { className: ok ? "mark" : "mark no" });
    node.innerHTML = ok
      ? '<svg viewBox="0 0 14 14" role="img" aria-label="Passed"><path d="M2.5 7.5l3 3 6-7"/></svg>'
      : '<svg viewBox="0 0 14 14" role="img" aria-label="Blocked"><path d="M7 2.5v5.5M7 11.3v.1"/></svg>';
    return node;
  };

  // --- The hero, with the shader from frontend/components/ember.tsx ---------------------------
  const FRAGMENT = `
precision highp float;
uniform vec2 size;
uniform float time;
float hash(vec2 p){ vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
float noise(vec2 p){
  vec2 i = floor(p), f = fract(p);
  f = f * f * (3. - 2. * f);
  return mix(mix(hash(i), hash(i + vec2(1., 0.)), f.x), mix(hash(i + vec2(0., 1.)), hash(i + vec2(1., 1.)), f.x), f.y);
}
float fbm(vec2 p){
  float v = 0., a = .5;
  for (int i = 0; i < 5; i++) { v += a * noise(p); p = mat2(1.6, 1.2, -1.2, 1.6) * p; a *= .5; }
  return v;
}
float sparks(vec2 p, float scale, float speed){
  p = p * scale + vec2(time * speed * .35, -time * speed);
  p.x += sin(p.y * .7 + time * .3) * .35;
  vec2 cell = floor(p), q = fract(p) - .5;
  float seed = hash(cell);
  vec2 at = (vec2(hash(cell + 7.1), hash(cell + 3.7)) - .5) * .7;
  float glow = smoothstep(.055, .0, length((q - at) * vec2(1., .6)));
  return glow * step(.8, seed) * (.45 + .55 * sin(time * 2.4 + seed * 50.));
}
void main(){
  vec2 p = (gl_FragCoord.xy - .5 * size) / size.y;
  float wide = size.x / size.y;
  vec2 heart = vec2(.075 * wide, .03);
  vec2 warp = vec2(fbm(p * 1.7 + time * .035), fbm(p * 1.7 + vec2(5.2, 1.3) - time * .03));
  float rock = fbm(p * vec2(1.5, 3.1) + warp * 2. + vec2(-time * .05, 0.));
  float crack = 1. - abs(2. * fbm(p * vec2(1.9, 3.6) + warp * 2.6 + vec2(-time * .04, time * .012)) - 1.);
  crack = pow(crack, 10.);
  float heat = exp(-length((p - heart) * vec2(.9, 1.15)) * 2.5);
  vec3 color = mix(vec3(.04, .026, .024), vec3(.42, .13, .035), smoothstep(.36, .8, rock) * (.12 + heat * 2.1));
  color += vec3(1., .34, .08) * crack * (.07 + heat * 1.7);
  color += vec3(1., .5, .19) * pow(heat, 1.9) * (.35 + rock * 1.1);
  color += vec3(1., .74, .42) * pow(heat, 5.) * .8;
  color += vec3(1., .5, .2) * (sparks(p, 7., .5) + sparks(p + 3.7, 12., .8) * .7) * (.35 + heat * 1.4);
  color *= mix(.3, 1., smoothstep(-.42 * wide, .06 * wide, p.x));
  color *= 1. - .45 * smoothstep(.25, .75, abs(p.y));
  color *= mix(.5, 1., smoothstep(.7, 1.25, wide));
  color = 1. - exp(-color * 1.25);
  color += (hash(gl_FragCoord.xy + fract(time)) - .5) * .035;
  gl_FragColor = vec4(color, 1.);
}`;

  function ember(canvas) {
    const gl = canvas.getContext("webgl", { antialias: false, alpha: false, powerPreference: "low-power" });
    if (!gl) return canvas.remove(); // The CSS gradient behind the canvas stays visible.
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, "attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}"], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return canvas.remove();
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const position = gl.getAttribLocation(program, "a");
    gl.enableVertexAttribArray(position);
    gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
    const size = gl.getUniformLocation(program, "size");
    const time = gl.getUniformLocation(program, "time");
    let frame = 0;
    let visible = true;
    const draw = (now) => {
      gl.uniform1f(time, 40 + now / 1000);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    };
    const loop = (now) => {
      draw(now);
      frame = visible && !still.matches ? requestAnimationFrame(loop) : 0;
    };
    const wake = () => {
      if (!frame) frame = requestAnimationFrame(loop);
    };
    new ResizeObserver(() => {
      const scale = Math.min(devicePixelRatio, 1.5) * 0.6;
      canvas.width = Math.max(1, Math.round(canvas.clientWidth * scale));
      canvas.height = Math.max(1, Math.round(canvas.clientHeight * scale));
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.uniform2f(size, canvas.width, canvas.height);
      draw(performance.now());
    }).observe(canvas);
    new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (visible) wake();
    }).observe(canvas);
    still.addEventListener("change", wake);
  }

  const hero = $(".hero");
  if (hero) {
    ember($("canvas", hero));
    const nav = $(".nav");
    new IntersectionObserver(([entry]) => nav.classList.toggle("over", entry.isIntersecting), { rootMargin: "-68px 0px 0px" }).observe(hero);
    const atTop = () => nav.classList.toggle("top", scrollY < 4);
    addEventListener("scroll", atTop, { passive: true });
    atTop();
  }

  // --- The recorded investigation ---------------------------------------------------------------
  const replay = $(".replay");
  if (replay) {
    const steps = JSON.parse($("#replay-steps").textContent);
    const body = $(".body", replay);
    const title = $("h2", replay);
    const actions = $(".actions", replay);
    const [left, right] = $$(".meta span", replay);
    const segments = $$(".segments i", replay);
    const finished = { title: title.textContent, body: [...body.childNodes], left: left.textContent, right: right.textContent };
    const line = (at) => el("li", {}, el("b", { textContent: steps[at][0] }), el("span", { textContent: steps[at][1] }));
    let timer = 0;

    // Hold the height of the tallest step, so the page does not move while it plays.
    const finalCard = replay.cloneNode(true);
    const hold = () => {
      const trial = finalCard.cloneNode(true);
      trial.inert = true;
      trial.style.cssText = `position: absolute; visibility: hidden; min-height: 0; width: ${replay.getBoundingClientRect().width}px`;
      replay.after(trial);
      let tallest = trial.getBoundingClientRect().height;
      $("h2", trial).textContent = "TXN-500000";
      $(".actions", trial).hidden = true;
      steps.forEach((_, at) => {
        const first = Math.max(0, at - 2);
        $(".body", trial).replaceChildren(el("ul", {}, ...steps.slice(first, at + 1).map((_, i) => line(first + i))));
        tallest = Math.max(tallest, trial.getBoundingClientRect().height);
      });
      trial.remove();
      replay.style.minHeight = `${Math.ceil(tallest)}px`;
    };
    let width = 0;
    new ResizeObserver(() => {
      if (replay.offsetWidth === width) return;
      width = replay.offsetWidth;
      hold();
    }).observe(replay);
    document.fonts.ready.then(hold);

    const show = (at) => {
      if (at === steps.length) {
        title.textContent = finished.title;
        body.replaceChildren(...finished.body);
        left.textContent = finished.left;
        right.textContent = finished.right;
        actions.hidden = false;
        segments.forEach((segment) => (segment.className = "done"));
        return;
      }
      if (at === 0) {
        title.textContent = "TXN-500000";
        actions.hidden = true;
        body.replaceChildren(el("ul"));
      }
      const list = $("ul", body);
      list.append(line(at));
      if (list.children.length > 3) list.firstChild.remove();
      segments.forEach((segment, i) => (segment.className = i < at ? "done" : i === at ? "now" : ""));
      left.textContent = `Step ${at + 1} of ${steps.length}`;
      right.textContent = `${at} done`;
      timer = setTimeout(show, at === steps.length - 1 ? 900 : 780, at + 1);
    };
    $("[data-replay]", replay).addEventListener("click", () => {
      clearTimeout(timer);
      show(0);
    });
    if (!still.matches) timer = setTimeout(show, 1400, 0);
  }

  // --- Recordings: a still image until it is on screen, and a button to stop it ---------------------
  for (const screen of $$(".screen[data-gif]")) {
    const image = $("img", screen);
    const button = el("button", { type: "button", className: "motion" });
    const state = { still: image.getAttribute("src"), stopped: still.matches, seen: false };
    const draw = () => {
      const moving = !state.stopped && state.seen;
      const source = moving ? screen.dataset.gif : state.still;
      if (image.getAttribute("src") !== source) image.src = source;
      button.textContent = state.stopped ? "Play" : "Stop";
      button.setAttribute("aria-label", state.stopped ? "Play the recording" : "Stop the recording");
    };
    button.addEventListener("click", () => {
      state.stopped = !state.stopped;
      state.seen = true;
      draw();
    });
    screen.append(button);
    new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting && !state.seen) {
        state.seen = true;
        draw();
      }
    }, { rootMargin: "200px" }).observe(screen);
    screen.addEventListener("swap", ({ detail }) => {
      state.still = detail.still;
      screen.dataset.gif = detail.gif;
      image.alt = detail.alt;
      $("figcaption", screen).textContent = detail.caption;
      draw();
    });
    draw();
  }

  /** Arrow keys move between tabs, as in any tab list. */
  const tabs = (list, choose) => {
    const all = $$("[role=tab]", list);
    const select = (tab, focus) => {
      for (const other of all) {
        other.setAttribute("aria-selected", other === tab);
        other.tabIndex = other === tab ? 0 : -1;
      }
      if (focus) tab.focus();
      choose(tab);
    };
    list.addEventListener("click", (event) => {
      const tab = event.target.closest("[role=tab]");
      if (tab) select(tab);
    });
    list.addEventListener("keydown", (event) => {
      const at = all.indexOf(document.activeElement);
      const to = { ArrowRight: at + 1, ArrowDown: at + 1, ArrowLeft: at - 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[event.key];
      if (at < 0 || to === undefined) return;
      event.preventDefault();
      select(all[(to + all.length) % all.length], true);
    });
  };

  const demo = $(".demo");
  if (demo) {
    const screen = $(".screen", demo);
    tabs($("[role=tablist]", demo), (tab) => {
      const { name, alt, caption } = tab.dataset;
      screen.setAttribute("aria-labelledby", tab.id);
      screen.dispatchEvent(new CustomEvent("swap", { detail: { still: `images/demo-${name}.webp`, gif: `images/demo-${name}.gif`, alt, caption } }));
      if (matchMedia("(max-width: 940px)").matches) tab.scrollIntoView({ block: "nearest", inline: "center" });
    });
  }

  // --- Six payments and their seven checks -------------------------------------------------------
  const picker = $("#picker");
  if (picker) {
    const payments = JSON.parse($("#payments").textContent);
    tabs($("[role=tablist]", picker), (tab) => {
      const payment = payments[tab.dataset.id];
      $("[role=tabpanel]", picker).setAttribute("aria-labelledby", tab.id);
      $(".verdict .id", picker).textContent = `${tab.dataset.id}, ${payment.amount}`;
      $(".verdict h3", picker).textContent = payment.verdict;
      $(".verdict p", picker).textContent = payment.reason;
      $(".checks", picker).replaceChildren(
        ...payment.checks.map(([label, passed, detail]) => el("li", {}, mark(passed), el("div", {}, el("b", { textContent: label }), el("span", { textContent: detail })))),
      );
      const passed = payment.checks.filter((check) => check[1]).length;
      $("#passed", picker).textContent = `${passed} of 7 checks pass`;
    });
  }

  // --- Screenshots -------------------------------------------------------------------------------
  const shots = $$(".shots li");
  if (shots.length) {
    const filters = $("#filters");
    filters.hidden = false;
    filters.addEventListener("click", (event) => {
      const chip = event.target.closest("button");
      if (!chip) return;
      for (const other of $$("button", filters)) other.setAttribute("aria-pressed", other === chip);
      for (const shot of shots) shot.hidden = chip.dataset.group !== "all" && shot.dataset.group !== chip.dataset.group;
      $("#shown").textContent = `${shots.filter((shot) => !shot.hidden).length} screenshots shown`;
    });

    const viewer = $("dialog.viewer");
    const picture = $("img", viewer);
    const text = $("p", viewer);
    let current = shots[0];
    const open = (shot) => {
      current = shot;
      const image = $("img", shot);
      picture.src = image.getAttribute("src");
      picture.alt = image.alt;
      text.replaceChildren(el("b", { textContent: $("b", shot).textContent }), ` ${$("span", shot).textContent}`);
      if (!viewer.open) viewer.showModal();
    };
    const move = (by) => {
      const visible = shots.filter((shot) => !shot.hidden);
      open(visible[(visible.indexOf(current) + by + visible.length) % visible.length]);
    };
    for (const shot of shots) $("button", shot).addEventListener("click", () => open(shot));
    $("[data-back]", viewer).addEventListener("click", () => move(-1));
    $("[data-next]", viewer).addEventListener("click", () => move(1));
    $("[data-close]", viewer).addEventListener("click", () => viewer.close());
    viewer.addEventListener("click", (event) => event.target === viewer && viewer.close());
    viewer.addEventListener("keydown", (event) => {
      if (event.key === "ArrowLeft") move(-1);
      if (event.key === "ArrowRight") move(1);
    });
    viewer.addEventListener("close", () => $("button", current).focus());
  }

  // --- How ten events become one payment ----------------------------------------------------------
  const join = $("#join");
  if (join) {
    const rows = $$("tbody tr", join);
    const order = ["txn", "key", "trace", "ref"];
    const messages = {
      txn: "events carry the transaction ID. None of them says the customer was charged.",
      key: "events, once the shared idempotency key links each request to its retry.",
      trace: "events, now that trace IDs bring in both of the processor's answers.",
      ref: "events. The processor reference brings in the ledger failure and the settlement.",
    };
    const found = (row, upTo) => order.slice(0, upTo + 1).some((id) => row.dataset.by === id);
    tabs($("[role=tablist]", join), (tab) => {
      const at = order.indexOf(tab.dataset.id);
      $("[role=tabpanel]", join).setAttribute("aria-labelledby", tab.id);
      let count = 0;
      for (const row of rows) {
        const linked = found(row, at);
        count += linked;
        row.className = !linked ? "lost" : row.dataset.by === tab.dataset.id ? "fresh" : "";
      }
      $(".count b", join).textContent = `${count} of 10`;
      $(".count span", join).textContent = messages[tab.dataset.id];
    });
  }

  for (const button of $$(".cmd button")) {
    button.hidden = false;
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText($("pre", button.parentNode).textContent.trim());
        button.firstChild.data = "Copied";
      } catch {
        button.firstChild.data = "Not copied";
      }
      setTimeout(() => (button.firstChild.data = "Copy"), 1800);
    });
  }
})();
