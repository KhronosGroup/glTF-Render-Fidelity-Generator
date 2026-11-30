# Sufficit.Graphics

[Sufficit.Graphics](https://github.com/sufficit/sufficit-graphics) is an MIT-licensed .NET library with its own
WebGPU renderer: C# builds the WGSL shaders and a binary frame packet, and a small JavaScript executor replays it.

`render.mjs` follows the generator's command-renderer protocol. For each scenario it:

1. serves the scenario's model and environment next to the published viewer (by default it proxies
   <https://sufficit.github.io/sufficit-graphics/>; set `SUFFICIT_GRAPHICS_VIEWER` to a local `wwwroot` or another
   URL);
2. opens the viewer in headless Chrome (puppeteer) with WebGPU on SwiftShader, using the scenario's camera, field of
   view and HDR, and the model's rest pose. The viewer's fidelity preset encodes the output like this repository's
   Blender Cycles harness (`test/renderers/blender-cycles/render.py`): exposure 1/0.6, the ACES fit, then a 1/2.2
   gamma, so the comparison measures shading rather than different view transforms;
3. waits until the model is drawn and the environment's irradiance and prefiltered cube are in use;
4. captures over a black and over a white background and recovers the transparent background from the pair.

Excluded scenario: `khronos-MetalRoughSpheres-LDR` (its environment is a JPEG; the viewer decodes Radiance `.hdr` only).
