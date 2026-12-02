# Render fidelity tools

This package contains tools and testing processes to ensure high-fidelity 3D model rendering as well as compare rendering qualities across renderers. See `test/results-viewer.html` if running this package locally. An online version of the current results can be found at [https://github.khronos.org/glTF-Render-Fidelity-Generator/comparison/](https://github.khronos.org/glTF-Render-Fidelity-Generator/comparison/)

## Development

The repository has been tested on Windows and Linux systems.

The following commands are available when working with the repository:

Command                         | Description
------------------------------- | -----------
`npm run setup`                 | Fetch Filament, model-viewer and the other renderers
`npm run build`                 | Build artifacts required to run testing and review tools
`npm run clean`                 | Deletes all build artifacts
`npm run test`                  | Run a render fidelity check comparing `gltf-sample-viewer` to other renderers
`npm run render-goldens`        | Render the "golden" images for all renderers
`npm run fetch:<name>`          | Fetch a single dependency: `renderers`, `filament` or `model-viewer`
`npm run build:<name>`          | Build a single renderer: `gltf-sample-renderer`, `dspbr-pt` or `vk_gltf_renderer`

## Setup

> **Note:** This repository stores binary files with [Git LFS](https://git-lfs.com/). Install it and run `git lfs install` once before cloning, otherwise the files are only small pointer files.

```
git clone git@github.com:KhronosGroup/glTF-Render-Fidelity-Generator.git
cd glTF-Render-Fidelity-Generator
git submodule update --init --recursive
```

The last two commands download several MBs of raw data, including the reference Sample Assets (`.glb`) and the reference renders (`.webp`).

Then, execute these steps to create a development environment with the desired renderers. Some native renderers (e.g. Blender) expect to find the executable already installed on the system.

1. `npm i`
2. `npm run setup`
3. *(optional)* `npm run build:vk_gltf_renderer -- --dlss --optix`
4. *(optional)* `npm run build:dspbr-pt`
5. *(optional)* `npm run fetch:model-viewer`
6. *(optional)* `npm run fetch:filament`
7. `npm run build:gltf-sample-renderer`
8. `npm run build`

### 3ds Max desktop viewport captures

The two opt-in renderers launch a dedicated 3ds Max process for each selected scenario. Run the generator from a signed-in Windows desktop with 3ds Max 2027.3, its glTF importer, MAXtoA and an Arnold-compatible GPU. Install Python 3.11 or later with Pillow and NumPy. Set `MAX_EXE` to choose another installation path and `PYTHON` to choose the launcher interpreter. Complete the repository setup and build above, then run:

```sh
npm run render-goldens -- -r 3ds-max-nitrous 3ds-max-arnold-accelerated -s khronos-DamagedHelmet
```

Box and DamagedHelmet have reference captures from both viewports. The scenario supplies the camera orbit and target, vertical field of view, HDR environment and image size. The driver crops the native framebuffer to the requested resolution at the generator's device pixel ratio, encodes it as lossless WebP, and saves the capture settings and SHA-256 digest in the adjacent JSON receipt. For hidden skies, Nitrous provides the alpha channel. Arnold's two-background coverage measurement requires opaque surfaces and visible background around the subject. The driver rejects blended or transmissive materials for this mode.

The display transform approximates the Babylon.js 6.48.1 fitted ACES curve used for the original comparisons. The curve and matrices are adapted from Stephen Hill's work in [BakingLab](https://github.com/TheRealMJP/BakingLab/blob/master/BakingLab/ACES.hlsl). [MIT license](test/renderers/3ds-max/ACES-LICENSE.txt)

The images are viewport renders of the Khronos sample assets. Box is © 2017 Cesium, CC BY 4.0. The DamagedHelmet glTF rebuild is © 2018 ctxwing, CC BY 4.0. The earlier model is © 2016 theblueturtle_, CC BY-NC 4.0. [Box credits and license](https://github.com/KhronosGroup/glTF-Sample-Assets/blob/e124e8d8d7330a5372bc2b4d00d39a4a9d7997ea/Models/Box/README.md#legal) · [DamagedHelmet credits and licenses](https://github.com/KhronosGroup/glTF-Sample-Assets/blob/e124e8d8d7330a5372bc2b4d00d39a4a9d7997ea/Models/DamagedHelmet/README.md#legal)

### Fidelity Test CLI

For `npm run test`, we support these command line options:

Command            | Default             | Description
--------------------|----------- | -----------
  -c, --config      |  | Path to configuration json.
  -r, --renderer    | gltf-sample-viewer | The renderer to fidelity test, must be a web-based renderer.
  -s, --scenario    |  | Limit to specific scenarios. This now also allows you to specify multiple scenarios in the whitelist.  You can use a full name or a partial name of scenarios and it will match against all that contain that scenario substring.
  -p, --port        | 9040  | Port for web server.
  -d, --dry-run      | false | Lists which images would be rendered but doesn't render.  Useful when trying to figure out which tests will run given that command line.
  -q, --quiet        | false | Hide the puppeteer controlled browser.  This can allow you to work on the computer while it is running in the background.

To run a subset of scenarios do something like this:

```
% npm run test -- --scenario=texture --quiet
```

*NOTE: In the above example, the `--` is required to separate the arguments to `npm run test` from the arguments to the script itself.*

After running `npm run test`, you can look at the results by starting a local web server (e.g. `npx http-server`) in this folder, then opening `test/results-viewer.html` in a browser.

### Render Goldens CLI

For `npm run render-goldens`, we support these command line options:

Command            | Default             | Description
--------------------|----------- | -----------
  -c, --config      |  | Path to configuration json.
  -r, --renderer    |  | Limit to specific renderers, by label (see [Supported renderers](#supported-renderers)). This now allows you to specify multiple renderers in the whitelist, rather than only one.
  -s, --scenario    |  | Limit to specific scenarios. This now also allows you to specify multiple scenarios in the whitelist.  You can use a full name or a partial name of scenarios and it will match against all that contain that scenario substring.
  -p, --port        | 9040  | Port for web server.
  -m, --missing-only | false | Only render if an output image is missing.  Very useful when adding new tests.
  -d, --dry-run      | false | Lists which images would be rendered but doesn't render.  Useful when trying to figure out which tests will run given that command line.
  -q, --quiet        | false | Hide the puppeteer controlled browser.  This can allow you to work on the computer while it is running in the background.

#### Supported renderers

Name                              | Label                  | Rendering Type | Platform
--------------------------------- | ---------------------- | -------------- | --------
gltf-sample-viewer                | `gltf-sample-viewer`   | Real-Time      | Web
`<model-viewer>`                  | `model-viewer`         | Real-Time      | Web
three.js                          | `three`                | Real-Time      | Web
filament.js                       | `filament`             | Real-Time      | Web, Android
babylon.js                        | `babylon`              | Real-Time      | Web
RhodoniteTS                       | `rhodonite`            | Real-Time      | Web
Phasma Viewer                     | `phasma-viewer`        | Real-Time      | Web
Enterprise PBR WebGL Path Tracer  | `dspbr-pt`             | Path Tracing   | Web
three-gpu-pathtracer              | `three-gpu-pathtracer` | Path Tracing   | Web
Dassault STELLAR                  | `stellar`              | Path Tracing   | Windows, Linux
Chaos Group V-Ray (via vray_gltf) | `vray`                 | Path Tracing   | Linux, Windows, MacOS
Blender Cycles                    | `blender-cycles`       | Path Tracing   | Linux, Windows, MacOS
3ds Max Nitrous Viewport           | `3ds-max-nitrous`       | Rasterization  | Windows
3ds Max Arnold Accelerated Viewport | `3ds-max-arnold-accelerated` | GPU Path Tracing | Windows
Vulkan RTX Path Tracer            | `vk-gltf-renderer`     | Path Tracing   | Linux, Windows, MacOS

To run a subset of renders or scenarios do something like this:

```
% npm run render-goldens -- --renderer=filament --renderer=gltf-sample-viewer --scenario=clearcoat -q 
```

*NOTE: In the above example, the `--` is required to separate the arguments to `npm run render-goldens` from the arguments to the script itself.*
