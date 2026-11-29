# Sufficit.Graphics

[Sufficit.Graphics](https://github.com/sufficit/sufficit-graphics) is an MIT-licensed .NET library with its own
WebGPU renderer: C# builds the WGSL shaders and a binary frame packet, and a small JavaScript executor replays it.

`render.mjs` follows the generator's command-renderer protocol. For each scenario it:

1. serves the scenario's model and environment next to the published viewer (by default it proxies
   <https://sufficit.github.io/sufficit-graphics/>; set `SUFFICIT_GRAPHICS_VIEWER` to a local `wwwroot` or another
   URL);
2. opens the viewer in headless Chrome (puppeteer) with WebGPU on SwiftShader, using the scenario's camera, field of
   view and HDR, no tone mapping, and the model's rest pose;
3. waits until the model is drawn and the environment's irradiance and prefiltered cube are in use;
4. captures over a black and over a white background and recovers the transparent background from the pair.

Excluded scenarios: `khronos-MetalRoughSpheres-LDR` (JPEG environment) and `khronos-SpecGlossVsMetalRough`
(`KHR_materials_pbrSpecularGlossiness` is not supported).
