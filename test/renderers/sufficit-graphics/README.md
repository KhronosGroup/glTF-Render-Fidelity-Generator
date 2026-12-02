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
4. captures over black and white backgrounds to recover transparency, then writes lossless WebP with sharp.
   A scenario with a skybox uses one capture.

Excluded scenario: `khronos-MetalRoughSpheres-LDR` (its environment is a JPEG; the viewer decodes Radiance `.hdr` only).

The submission contains 86 images from the original 87 scenarios at generator revision `deaaba0`. Their dimensions
and decoded RGBA pixels were preserved during the migration from PNG to WebP. The generator can run the adapter for
additional scenarios. Goldens for the 86 scenarios introduced since that revision are outside this image set.
