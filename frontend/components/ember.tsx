"use client";

import { useEffect, useRef } from "react";

const VERTEX = "attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}";

/** Slow molten rock with drifting sparks, brightest behind the investigation card. */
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

  vec3 color = mix(vec3(.03, .05, .10), vec3(.06, .20, .44), smoothstep(.36, .8, rock) * (.18 + heat * 2.1));
  color += vec3(.14, .46, .95) * crack * (.08 + heat * 1.6);
  color += vec3(.18, .66, .96) * pow(heat, 1.9) * (.32 + rock * 1.0);
  color += vec3(.52, .85, 1.0) * pow(heat, 5.) * .7;
  color += vec3(.36, .78, 1.0) * (sparks(p, 7., .5) + sparks(p + 3.7, 12., .8) * .7) * (.35 + heat * 1.3);

  color *= mix(.3, 1., smoothstep(-.42 * wide, .06 * wide, p.x));
  color *= 1. - .45 * smoothstep(.25, .75, abs(p.y));
  color *= mix(.5, 1., smoothstep(.7, 1.25, wide)); // On a phone the text sits over the hottest part.
  color = 1. - exp(-color * 1.25);
  color += (hash(gl_FragCoord.xy + fract(time)) - .5) * .035;
  gl_FragColor = vec4(color, 1.);
}`;

function compile(gl: WebGLRenderingContext): WebGLProgram | null {
  const program = gl.createProgram();
  for (const [type, source] of [
    [gl.VERTEX_SHADER, VERTEX],
    [gl.FRAGMENT_SHADER, FRAGMENT],
  ] as const) {
    const shader = gl.createShader(type);
    if (!shader) return null;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  return gl.getProgramParameter(program, gl.LINK_STATUS) ? program : null;
}

export function Ember({ className = "" }: { className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const gl = canvas?.getContext("webgl", { antialias: false, alpha: false, powerPreference: "low-power" });
    if (!canvas || !gl) return; // The CSS gradient behind the canvas stays visible.
    const program = compile(gl);
    if (!program) return;

    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const position = gl.getAttribLocation(program, "a");
    gl.enableVertexAttribArray(position);
    gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
    const size = gl.getUniformLocation(program, "size");
    const time = gl.getUniformLocation(program, "time");

    const still = window.matchMedia("(prefers-reduced-motion: reduce)");
    let frame = 0;
    let visible = true;

    const draw = (now: number) => {
      gl.uniform1f(time, 40 + now / 1000);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    };
    const loop = (now: number) => {
      draw(now);
      frame = visible && !still.matches ? requestAnimationFrame(loop) : 0;
    };
    const wake = () => {
      if (!frame) frame = requestAnimationFrame(loop);
    };
    const resize = () => {
      // Soft shapes do not need full resolution, and this keeps integrated GPUs cool.
      const scale = Math.min(window.devicePixelRatio, 1.5) * 0.6;
      canvas.width = Math.max(1, Math.round(canvas.clientWidth * scale));
      canvas.height = Math.max(1, Math.round(canvas.clientHeight * scale));
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.uniform2f(size, canvas.width, canvas.height);
      draw(performance.now());
    };

    const resizing = new ResizeObserver(resize);
    const watching = new IntersectionObserver(([entry]) => {
      visible = entry?.isIntersecting ?? true;
      if (visible) wake();
    });
    resizing.observe(canvas);
    watching.observe(canvas);
    still.addEventListener("change", wake);
    resize();
    return () => {
      cancelAnimationFrame(frame);
      resizing.disconnect();
      watching.disconnect();
      still.removeEventListener("change", wake);
    };
  }, []);

  return <canvas ref={ref} aria-hidden className={className} />;
}
