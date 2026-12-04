/* @license
 * Copyright 2020 Google LLC. All Rights Reserved.
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

import {css, html, LitElement} from 'lit';
import {customElement, property} from 'lit/decorators.js';
import {initUNetFromURL} from 'oidn-webgpu';
import {OIDNDenoiser, WebGPUPathTracer} from 'three-gpu-pathtracer/webgpu';
import {DRACOLoader} from 'three/examples/jsm/loaders/DRACOLoader.js';
import {GLTFLoader} from 'three/examples/jsm/loaders/GLTFLoader.js';
import {HDRLoader} from 'three/examples/jsm/loaders/HDRLoader.js';
import {KTX2Loader} from 'three/examples/jsm/loaders/KTX2Loader.js';
import {ACESFilmicToneMapping, Box3, EquirectangularReflectionMapping, Group, MathUtils, PerspectiveCamera, Scene, Sphere, SRGBColorSpace, Texture, TextureLoader, WebGPURenderer} from 'three/webgpu';

import {ScenarioConfig} from '../../common.js';

const DRACO_DECODER_PATH =
    'https://www.gstatic.com/draco/versioned/decoders/1.5.6/';
const KTX2_TRANSCODER_PATH =
    'https://cdn.jsdelivr.net/npm/three@0.187.0/examples/jsm/libs/basis/';

// Open Image Denoise weights using the albedo and normal buffers, next to the
// renderer page
const DENOISER_WEIGHTS_URL = './rt_hdr_alb_nrm.tza';

const MAX_SAMPLES = 100;

const $initialize = Symbol('initialize');
const $updateScenario = Symbol('updateScenario');
const $updateSize = Symbol('updateSize');
const $loadEnvironment = Symbol('loadEnvironment');
const $canvas = Symbol('canvas');
const $renderer = Symbol('renderer');
const $pathTracer = Symbol('pathTracer');
const $scene = Symbol('scene');
const $camera = Symbol('camera');
const $gltfLoader = Symbol('gltfLoader');

@customElement('three-gpu-pathtracer-viewer')
export class ThreePathTracerViewer extends LitElement {
  @property({type: Object}) scenario: ScenarioConfig|null = null;
  private[$canvas]: HTMLCanvasElement|null = null;
  private[$renderer]!: WebGPURenderer;
  private[$pathTracer]: any;
  private[$scene]!: Scene;
  private[$camera]!: PerspectiveCamera;
  private[$gltfLoader]!: GLTFLoader;

  updated(changedProperties: Map<string, any>) {
    super.updated(changedProperties);
    this[$updateSize]();

    if (changedProperties.has('scenario') && this.scenario != null) {
      this[$updateScenario](this.scenario).catch((error) => {
        console.error(`three-gpu-pathtracer failed to render scenario: ${
            error?.stack ?? error}`);
        // Lets the framework fail this scenario instead of waiting for it
        this.dispatchEvent(new CustomEvent(
            'model-error', {detail: {message: String(error?.message ?? error)}}));
      });
    }
  }

  static get styles() {
    return css`
:host {
 display: block;
}
`;
  }

  render() {
    return html`<canvas id="canvas"></canvas>`;
  }

  private async[$initialize]() {
    this[$canvas] = this.shadowRoot!.querySelector('canvas');
    this[$camera] = new PerspectiveCamera(45, 1, 0.01, 2000);
    this[$scene] = new Scene();

    const renderer = new WebGPURenderer(
        {canvas: this[$canvas] || undefined, trackTimestamp: true});
    await renderer.init();
    renderer.toneMapping = ACESFilmicToneMapping;
    renderer.setClearAlpha(0);
    this[$renderer] = renderer;

    const pathTracer = new WebGPUPathTracer(renderer);
    pathTracer.maxSamples = MAX_SAMPLES;
    pathTracer.fadeDuration = 0;
    pathTracer.setDenoiser(new OIDNDenoiser({
      initUNetFromURL,
      auxWeightsUrl: DENOISER_WEIGHTS_URL,
    }));
    this[$pathTracer] = pathTracer;

    const dracoLoader = new DRACOLoader().setDecoderPath(DRACO_DECODER_PATH);
    const ktx2Loader = new KTX2Loader()
                           .setTranscoderPath(KTX2_TRANSCODER_PATH)
                           .detectSupport(renderer);

    this[$gltfLoader] = new GLTFLoader()
                            .setDRACOLoader(dracoLoader)
                            .setKTX2Loader(ktx2Loader);
  }

  private async[$updateScenario](scenario: ScenarioConfig) {
    // call initialize here instead of inside constructor because in lit
    // element's life cycle, canvas element is added to dom after the
    // constructor is called.
    if (this[$renderer] == null) {
      await this[$initialize]();
    }

    const {
      orbit,
      target,
      verticalFoV,
      renderSkybox,
      lighting,
      model,
    } = scenario;

    const renderer = this[$renderer];
    const pathTracer = this[$pathTracer];
    const scene = this[$scene];
    const camera = this[$camera];

    renderer.setAnimationLoop(null);
    scene.clear();

    // load assets
    const [environment, gltf] = await Promise.all([
      this[$loadEnvironment](lighting),
      this[$gltfLoader].loadAsync(model),
    ]);

    environment.mapping = EquirectangularReflectionMapping;
    scene.environment = environment;
    scene.background = renderSkybox ? environment : null;

    // remove directional light parents to replicate issue with light targets
    // after cloning a gltf model
    // see mrdoob/three#17370
    const targets: any[] = [];
    gltf.scene.traverse((child: any) => {
      if (child.isLight && child.target) {
        targets.push(child.target);
      }
    });
    targets.forEach(target => target.removeFromParent());

    const targetGroup = new Group();
    targetGroup.position.set(-target.x, -target.y, -target.z);
    targetGroup.add(gltf.scene);
    targetGroup.updateMatrixWorld(true);
    scene.add(targetGroup);

    const box = new Box3().setFromObject(targetGroup);
    const sphere = new Sphere();
    box.getBoundingSphere(sphere);

    // update camera
    const radius = Math.max(orbit.radius, sphere.radius, 1e-5);
    camera.near = 2 * radius / 1000;
    camera.far = 2 * radius;

    // A radius of 0 would discard the orbit angles, leaving lookAt degenerate
    camera.position.setFromSphericalCoords(
        Math.max(orbit.radius, 1e-5),
        MathUtils.DEG2RAD * orbit.phi,
        MathUtils.DEG2RAD * orbit.theta);
    camera.lookAt(0, 0, 0);
    camera.fov = verticalFoV;
    this[$updateSize]();

    await pathTracer.setScene(scene, camera);

    // the "complete" event fires once every pixel has reached the sample count
    // and the denoised result is drawn
    const onComplete = () => {
      pathTracer.removeEventListener('complete', onComplete);
      this.dispatchEvent(
          new CustomEvent('model-visibility', {detail: {visible: true}}));
    };
    pathTracer.addEventListener('complete', onComplete);

    renderer.setAnimationLoop(() => pathTracer.renderSample());
  }

  private async[$loadEnvironment](url: string): Promise<Texture> {
    if (/\.hdr$/i.test(url)) {
      return new HDRLoader().loadAsync(url);
    }

    const texture = await new TextureLoader().loadAsync(url);
    texture.colorSpace = SRGBColorSpace;
    return texture;
  }

  private[$updateSize]() {
    if (this[$canvas] == null || this.scenario == null ||
        this[$renderer] == null) {
      return;
    }

    const renderer = this[$renderer];
    const camera = this[$camera];
    const {dimensions} = this.scenario;

    const dpr = window.devicePixelRatio;
    const {width, height} = dimensions;

    renderer.setPixelRatio(dpr);
    renderer.setSize(width, height);

    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  }
}
