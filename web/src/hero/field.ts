import type { CanvasSize } from "../lib/canvas.ts";
import type { Side } from "../data/types.ts";

/**
 * A field of short strokes, drawn in one WebGL call with no vertex data: the shader finds each
 * stroke's place from its number. A trade is a wavefront that leans the strokes it passes.
 */

const WAVES = 32;
const QUIET_AREAS = 4;
const SPACING = 17;
/** Seconds until a wave has faded out. */
const LIFETIME = 4.5;

const UNIFORMS = [
  "uSize",
  "uRatio",
  "uTime",
  "uSpacing",
  "uColumns",
  "uWaveCount",
  "uWaves",
  "uQuiet",
  "uPointer",
  "uInk",
  "uBuy",
  "uSell",
] as const;

const VERTEX = `#version 300 es
precision highp float;

uniform vec2 uSize;
uniform float uRatio;
uniform float uTime;
uniform float uSpacing;
uniform int uColumns;
uniform int uWaveCount;
uniform vec4 uWaves[${WAVES}];        // x, y, age, strength: above 0 for a buy, below 0 for a sell
uniform vec4 uQuiet[${QUIET_AREAS}];  // left, top, right, bottom of text that must stay readable
uniform vec3 uPointer;                // x, y, strength
uniform vec3 uInk;
uniform vec3 uBuy;
uniform vec3 uSell;

out vec4 vColor;
out float vAcross;
out float vHalfWidth;

void main() {
  vec2 cell = vec2(gl_InstanceID % uColumns, gl_InstanceID / uColumns);
  vec2 at = (cell + 0.5 * vec2(mod(cell.y, 2.0), 1.0)) * uSpacing;

  float drift = sin(at.x * 0.0042 + uTime * 0.22 + 1.9 * sin(at.y * 0.0051 - uTime * 0.13));
  float swell = sin(at.y * 0.0067 - at.x * 0.0023 + uTime * 0.17 + drift);

  float lean = 0.0;
  for (int i = 0; i < uWaveCount; i++) {
    vec4 wave = uWaves[i];
    float age = wave.z;
    float strength = abs(wave.w);
    float front = 60.0 + 560.0 * age - 60.0 * age * age;
    float behind = (front - distance(at, wave.xy)) / mix(70.0, 210.0, strength);
    float body = behind > 0.0 ? exp(-behind * 1.5) : exp(-behind * behind * 14.0);
    lean += sign(wave.w) * body * mix(0.35, 1.25, strength) * exp(-age * 0.95);
  }
  lean = clamp(lean, -1.0, 1.0);
  float force = abs(lean);

  vec2 fromPointer = at - uPointer.xy;
  float touch = uPointer.z * exp(-dot(fromPointer, fromPointer) / 16000.0);
  float around = atan(fromPointer.y, fromPointer.x) + 1.5708;

  float angle = mix(0.32 * drift, -0.98 * sign(lean), smoothstep(0.0, 0.55, force));
  angle = mix(angle, around, touch * (1.0 - force));

  float quiet = 0.0;
  for (int i = 0; i < ${QUIET_AREAS}; i++) {
    vec2 outside = max(uQuiet[i].xy - at, at - uQuiet[i].zw);
    quiet = max(quiet, 1.0 - smoothstep(-6.0, 70.0, max(outside.x, outside.y)));
  }

  float halfLength = 4.3 + 2.4 * swell + 6.5 * force + 3.5 * touch;
  vHalfWidth = 0.68 + 0.22 * swell + 1.0 * force + 0.25 * touch;
  float alpha = mix(0.46 + 0.24 * swell, 1.0, max(smoothstep(0.02, 0.5, force), touch * 0.8));
  vColor = vec4(mix(uInk, lean > 0.0 ? uBuy : uSell, smoothstep(0.02, 0.3, force)), alpha * (1.0 - quiet));

  vec2 corner = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2.0 - 1.0;
  float feather = 1.0 / uRatio;
  vAcross = corner.y * (vHalfWidth + feather);
  vec2 along = vec2(cos(angle), sin(angle));
  vec2 point = at + along * corner.x * halfLength + vec2(-along.y, along.x) * vAcross;
  gl_Position = vec4((point / uSize * 2.0 - 1.0) * vec2(1.0, -1.0), 0.0, 1.0);
}`;

const FRAGMENT = `#version 300 es
precision highp float;

uniform float uRatio;
in vec4 vColor;
in float vAcross;
in float vHalfWidth;
out vec4 color;

void main() {
  float alpha = vColor.a * clamp((vHalfWidth - abs(vAcross)) * uRatio + 0.5, 0.0, 1.0);
  color = vec4(vColor.rgb * alpha, alpha);
}`;

export interface Rect {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export interface FieldColors {
  ink: string;
  buy: string;
  sell: string;
}

interface Wave {
  x: number;
  y: number;
  start: number;
  /** Above 0 for a buy, below 0 for a sell. */
  lean: number;
}

export interface TickField {
  resize(size: CanvasSize, quiet: Rect[]): void;
  /** Starts a wave. The strength goes from 0 to 1. */
  strike(x: number, y: number, side: Side, strength: number, seconds: number): void;
  point(x: number, y: number, strength: number): void;
  draw(seconds: number): void;
  dispose(): void;
}

function compile(gl: WebGL2RenderingContext, type: number, source: string): WebGLShader {
  const shader = gl.createShader(type);
  if (!shader) throw new Error("WebGL cannot create a shader");
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS) && !gl.isContextLost()) {
    throw new Error(gl.getShaderInfoLog(shader) ?? "The shader does not compile");
  }
  return shader;
}

function rgb(hex: string): [number, number, number] {
  const value = Number.parseInt(hex.slice(1), 16);
  return [(value >> 16) / 255, ((value >> 8) & 255) / 255, (value & 255) / 255];
}

/** Returns null when the browser has no WebGL 2. */
export function createTickField(canvas: HTMLCanvasElement, colors: FieldColors): TickField | null {
  const gl = canvas.getContext("webgl2", { antialias: false, powerPreference: "low-power" });
  if (!gl) return null;

  const program = gl.createProgram();
  gl.attachShader(program, compile(gl, gl.VERTEX_SHADER, VERTEX));
  gl.attachShader(program, compile(gl, gl.FRAGMENT_SHADER, FRAGMENT));
  gl.linkProgram(program);
  gl.useProgram(program);
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

  // Looking a name up waits for the graphics card, so it happens once.
  const uniform = Object.fromEntries(
    UNIFORMS.map((name) => [name, gl.getUniformLocation(program, name)]),
  ) as Record<(typeof UNIFORMS)[number], WebGLUniformLocation | null>;
  let waves: Wave[] = [];
  let strokes = 0;

  gl.uniform1f(uniform.uSpacing, SPACING);
  gl.uniform3fv(uniform.uInk, rgb(colors.ink));
  gl.uniform3fv(uniform.uBuy, rgb(colors.buy));
  gl.uniform3fv(uniform.uSell, rgb(colors.sell));

  return {
    resize({ width, height, ratio }, quiet) {
      const columns = Math.ceil(width / SPACING) + 1;
      strokes = columns * (Math.ceil(height / SPACING) + 1);
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.uniform2f(uniform.uSize, width, height);
      gl.uniform1f(uniform.uRatio, ratio);
      gl.uniform1i(uniform.uColumns, columns);
      const areas = new Float32Array(QUIET_AREAS * 4).fill(-1e4);
      quiet.slice(0, QUIET_AREAS).forEach((area, i) => {
        areas.set([area.left, area.top, area.right, area.bottom], i * 4);
      });
      gl.uniform4fv(uniform.uQuiet, areas);
    },
    strike(x, y, side, strength, seconds) {
      waves = [
        ...waves,
        { x, y, start: seconds, lean: side === "buy" ? strength : -strength },
      ].slice(-WAVES);
    },
    point(x, y, strength) {
      gl.uniform3f(uniform.uPointer, x, y, strength);
    },
    draw(seconds) {
      gl.uniform1f(uniform.uTime, seconds);
      waves = waves.filter((wave) => seconds - wave.start < LIFETIME);
      gl.uniform1i(uniform.uWaveCount, waves.length);
      if (waves.length > 0) {
        gl.uniform4fv(
          uniform.uWaves,
          waves.flatMap(({ x, y, start, lean }) => [x, y, seconds - start, lean]),
        );
      }
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, strokes);
    },
    dispose() {
      gl.deleteProgram(program);
    },
  };
}
