// Purpose: render one Khronos glTF Render Fidelity scenario with Sufficit.Graphics (WebGPU) for the
//          glTF-Render-Fidelity-Generator "command" renderer protocol. The scene is captured twice, over a black and
//          over a white background, to recover a transparent background like the other renderers' goldens.
// Usage: node render.mjs '{"scenario": {...}, "outputFile": "path/to/sufficit-graphics-golden.webp"}'
//        Run from the generator root (puppeteer and sharp resolve from there). Environment:
//        SUFFICIT_GRAPHICS_VIEWER  published viewer: a local wwwroot directory or a URL
//                                  (default https://sufficit.github.io/sufficit-graphics/)
//        SUFFICIT_GRAPHICS_SETTLE  milliseconds to wait after the first frame (default 6000)
//        SUFFICIT_GRAPHICS_QUERY   extra viewer query options for experiments (for example envrot=90)
import { createServer } from "node:http";
import puppeteer from "puppeteer";
import sharp from "sharp";
import { readFile, mkdir } from "node:fs/promises";
import { existsSync, statSync } from "node:fs";
import { basename, dirname, extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { scenario, outputFile } = JSON.parse(process.argv[process.argv.length - 1]);
const viewer = process.env.SUFFICIT_GRAPHICS_VIEWER ?? "https://sufficit.github.io/sufficit-graphics/";
const settle = Number(process.env.SUFFICIT_GRAPHICS_SETTLE ?? 6000);
// Scenario paths are relative to the renderer directory, test/renderers/<name>/.
const rendererDirectory = resolve(process.cwd(), "test/renderers/sufficit-graphics");
const model = resolve(existsSync(rendererDirectory) ? rendererDirectory : here, scenario.model);
const lighting = resolve(existsSync(rendererDirectory) ? rendererDirectory : here, scenario.lighting);

const types = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm",
  ".json": "application/json", ".css": "text/css", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp" };
const local = !/^https?:/.test(viewer);
const prefix = local ? "/" : new URL(viewer).pathname;

const server = createServer(async (request, response) => {
  const path = decodeURIComponent(new URL(request.url, "http://x").pathname);
  try {
    let file = null;
    if (path.startsWith("/fidelity-model/")) file = join(dirname(model), path.slice("/fidelity-model/".length));
    else if (path.startsWith("/fidelity-environment/")) file = lighting;
    if (file == null && !local) {
      // Same-origin proxy to the published viewer, so model and environment requests need no CORS.
      const upstream = await fetch(new URL(path.slice(prefix.length), viewer));
      response.writeHead(upstream.status, { "content-type": upstream.headers.get("content-type") ?? "application/octet-stream" });
      response.end(Buffer.from(await upstream.arrayBuffer()));
      return;
    }
    if (file == null) {
      file = join(resolve(viewer), path.slice(prefix.length));
      if (!existsSync(file) || statSync(file).isDirectory()) file = join(resolve(viewer), "index.html");
    }
    response.writeHead(200, { "content-type": types[extname(file)] ?? "application/octet-stream" });
    response.end(await readFile(file));
  } catch {
    response.writeHead(404);
    response.end();
  }
}).listen(0, "127.0.0.1");
await new Promise((ok) => server.once("listening", ok));
const origin = `http://127.0.0.1:${server.address().port}`;

const { width, height } = scenario.dimensions;
const { theta, phi, radius } = scenario.orbit;
const { x, y, z } = scenario.target;
const query = new URLSearchParams({
  embed: "1", worker: "0", preset: "fidelity", still: "1",
  model: `/fidelity-model/${basename(model)}`, env: `/fidelity-environment/${basename(lighting)}`,
  radius: String(radius), fov: String(scenario.verticalFoV), elev: String(90 - phi), azim: String(theta),
  tx: String(x), ty: String(y), tz: String(z), skybox: scenario.renderSkybox ? "1" : "0"
});

const browser = await puppeteer.launch({ headless: true, protocolTimeout: 900000, args: [
  "--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-vulkan=swiftshader", "--use-webgpu-adapter=swiftshader",
  "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
const capture = async (background) => {
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  await page.setViewport({ width, height, deviceScaleFactor: 2 });
  const extra = process.env.SUFFICIT_GRAPHICS_QUERY ? `&${process.env.SUFFICIT_GRAPHICS_QUERY}` : "";
  await page.goto(`${origin}${prefix}?${query}&bg=${background}${extra}`);
  // Ready when something is drawn and "IBL ready" shows (the scenario HDR is decoded and its irradiance and
  // prefiltered cube are in use), or when the viewer reports an error.
  await page.waitForFunction(() => {
    const text = document.querySelector(".status")?.textContent ?? "";
    return (/IBL ready/.test(text) && /[1-9]\d* draws/.test(text)) || document.querySelector(".status .error") != null;
  }, { timeout: 600000 });
  const failure = await page.$eval(".status", (status) => status.querySelector(".error")?.textContent ?? null);
  if (failure != null) throw new Error(failure);
  // The viewer falls back to its demo when a model cannot be read; the status names the loaded file.
  const status = await page.$eval(".status", (element) => element.textContent ?? "");
  if (!status.includes(basename(model))) throw new Error(`Model not loaded: ${status.slice(0, 200)}`);
  await new Promise((ok) => setTimeout(ok, settle));
  const canvas = await page.$("canvas");
  const image = await sharp(await canvas.screenshot()).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
  await page.close();
  if (errors.length) throw new Error(errors.join("\n"));
  return image;
};

try {
  const black = await capture("0,0,0");
  if (!scenario.renderSkybox) {
    // Alpha matting: over black the pixel is a*c, over white it is a*c + (1 - a).
    const white = await capture("1,1,1");
    for (let i = 0; i < black.data.length; i += 4) {
      const lift = (white.data[i] - black.data[i] + white.data[i + 1] - black.data[i + 1] + white.data[i + 2] - black.data[i + 2]) / 3;
      const alpha = Math.min(1, Math.max(0, 1 - lift / 255));
      for (let c = 0; c < 3; c++) black.data[i + c] = alpha > 0 ? Math.min(255, Math.round(black.data[i + c] / alpha)) : 0;
      black.data[i + 3] = Math.round(alpha * 255);
    }
  }
  await mkdir(dirname(outputFile), { recursive: true });
  const { width, height, channels } = black.info;
  await sharp(black.data, { raw: { width, height, channels } })
    .webp({ lossless: true, exact: true, effort: 6 }).toFile(outputFile);
  console.log(`${scenario.name}: ${width}x${height} -> ${outputFile}`);
} finally {
  await browser.close();
  server.close();
}
