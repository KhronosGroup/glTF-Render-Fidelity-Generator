"""Run on the UI thread of the empty, dedicated interactive Max process."""
import json
import math
import os
import sys
import time
import traceback
from pathlib import Path

from PySide6 import QtCore, QtGui
from pymxs import runtime as rt
import qtmax


class Capture:
    def __init__(self, work, quit_after=True):
        self.work = Path(work)
        self.job = json.loads((self.work / 'job.json').read_text())
        self.scenario = self.job['scenario']
        self.quit_after = quit_after
        self.phases = []
        self.report = {}
        self.timer = QtCore.QTimer()
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.tick)
        self.step = self.setup
        self.timer.start(100)

    def tick(self):
        try:
            self.step()
        except Exception:
            self.finish(error=traceback.format_exc())

    def later(self, step, ms):
        self.step = step
        self.timer.start(ms)

    def setup(self):
        if list(rt.objects) or str(rt.maxFileName) or rt.getSaveRequired():
            raise RuntimeError('Capture requires a newly started empty Max scene.')
        rt.setQuietMode(True)
        if not rt.importFile(self.job['model'], rt.Name('noPrompt')):
            raise RuntimeError('3ds Max glTF import failed')
        # The importer sets its own glTF Neutral view. Match the fidelity viewer's
        # display transform on the native framebuffer, including emissive surfaces.
        mgr = rt.ColorPipelineMgr
        mgr.Mode = rt.Name('OCIO_Custom')
        driver = Path(self.job['driverDirectory'])
        mgr.OCIOConfigPath = self.job['ocioConfig']
        mgr.RenderingColorSpace, mgr.DataColorSpace = 'linear_rec709', 'Raw'
        for target in ('Global', 'Viewport'):
            mgr.SetDefaultDisplayViewTransform(rt.Name(target), False,
                                              display='sRGB', viewTransform='Babylon ACES')
        if 'Babylon ACES' not in str(rt.execute('(local a,d,v; ColorPipelineMgr.GetDefaultDisplayViewTransform #Viewport &a &d &v; v)')):
            raise RuntimeError('The Babylon display transform was not applied')
        if not any(not node.isTarget for node in rt.geometry):
            raise RuntimeError('The model import produced no geometry')
        sys.path.insert(0, str(driver))
        from material_inputs import apply_materials
        material_report = apply_materials(rt, self.job['materials'])
        ratio = self.job['pixelRatio']
        w, h = (self.scenario['dimensions'][i] * ratio for i in ('width', 'height'))
        self.width, self.height = w, h
        self.main = qtmax.GetQMaxMainWindow()
        self.window_geometry = self.main.saveGeometry()
        self.window_minimum = self.main.minimumSize()
        self.png_settings = (rt.pngio.getType(), rt.pngio.getAlpha())
        ops = rt.MAXtoAViewportOps
        self.arnold_settings = (ops.device, ops.resolutionDivisor, ops.maxUpscale, ops.interactivity)
        self.main.showNormal()
        self.main.setMinimumSize(w + 900, h + 520)
        self.main.resize(w + 900, h + 520)
        rt.viewport.setLayout(rt.Name('layout_1'))
        rt.renderWidth, rt.renderHeight = w, h
        rt.renderPixelAspect = 1.0
        xyz = self.scenario['target']
        unit = float(rt.units.decodeValue('1m'))
        target = rt.Point3(xyz['x'], -xyz['z'], xyz['y']) * unit
        orbit = self.scenario['orbit']
        theta, phi = map(math.radians, (orbit['theta'], orbit['phi']))
        axis = rt.Point3(math.sin(phi)*math.sin(theta), -math.sin(phi)*math.cos(theta), math.cos(phi))
        self.cam = rt.targetCamera(name='Fidelity Camera', target=rt.targetObject(pos=target),
                                   pos=target + axis * (orbit['radius'] * unit))
        rt.viewport.setCamera(self.cam)
        view = rt.NitrousGraphicsManager.GetActiveViewportSetting()
        view.ColorPipelineAutomaticModeEnabled = True
        rt.displaySafeFrames = True
        rt.viewport.setGridVisibility(rt.viewport.activeViewport, False)
        rt.clearSelection()
        rt.hideByCategory.cameras = rt.hideByCategory.lights = rt.hideByCategory.helpers = True
        self.env = rt.osl_HDRIenv()
        self.env.HDRI = self.job['lighting']
        self.env.HDRI_ColorSpace = 'linear_rec709'
        # The OSL shader uses atan2(x,y). Match the Cycles panorama's -atan2(y,x)+pi.
        self.env.rotation = 90.0
        self.env.clamp = False
        rt.environmentMap, rt.useEnvironmentMap = self.env, True
        if rt.classOf(rt.renderers.current) != rt.Arnold:
            rt.renderers.current = rt.Arnold()
        rt.renderers.current.env_ibl_enable = True
        self.sky = None
        self.report = dict(pid=os.getpid(), maxVersion=str(rt.maxVersion()), materials=material_report,
                           renderer=str(rt.classOf(rt.renderers.current)), metreInSceneUnits=unit,
                           cameraPosition=str(self.cam.pos), cameraTarget=str(target),
                           colorMode=str(rt.ColorPipelineMgr.Mode),
                           colorSpace=str(rt.ColorPipelineMgr.RenderingColorSpace),
                           environmentRotation=float(self.env.rotation),
                           environmentInput=str(self.env.HDRI_ColorSpace),
                           viewportDisplay=str(view.ColorPipelineDisplay),
                           viewportView=str(view.ColorPipelineViewTransform),
                           display=rt.execute('(local a,d,v; ColorPipelineMgr.GetDefaultDisplayViewTransform #Viewport &a &d &v; #(a,d,v) as string)'),
                           captures={})
        for mode in self.job['modes']:
            self.phases.append((mode, 'beauty'))
            if mode == '3ds-max-arnold-accelerated' and not self.scenario['renderSkybox']:
                self.phases.append((mode, 'white'))
        self.later(self.frame, 1100)

    def frame(self):
        self.native = tuple(int(v) for v in (rt.getViewSize().x, rt.getViewSize().y))
        gate = min(self.native[0]/self.width, self.native[1]/self.height)
        if gate < 1.08:
            raise RuntimeError(f'Viewport {self.native} is too small for a clean native crop.')
        t = math.tan(math.radians(self.scenario['verticalFoV'])/2)
        self.cam.fov = math.degrees(2 * math.atan(t * self.width/self.height * gate))
        self.report.update(framebuffer=self.native, overscanHorizontalFov=float(self.cam.fov),
                           outputSize=[self.width, self.height])
        self.begin()

    def begin(self):
        if not self.phases:
            return self.finish()
        self.mode, self.plate = self.phases.pop(0)
        skybox = self.scenario['renderSkybox']
        self.env.UseBackground = int(not skybox and self.mode == '3ds-max-arnold-accelerated')
        self.env.Background = rt.Color(*([255 if self.plate == 'white' else 0]*3))
        if self.mode == '3ds-max-nitrous':
            rt.MAXtoAViewportOps.off()
            self.sky = rt.SkyLight(name='Nitrous Environment')
            # "Use Scene Environment" gives the skylight and material reflections the same HDR.
            self.sky.sky_mode = 0
            # Creating a light can unhide this category and expose its viewport gizmo.
            rt.hideByCategory.lights = True
            view = rt.NitrousGraphicsManager.GetActiveViewportSetting()
            view.ViewportPreset = rt.Name('Quality')
            base_preset = str(view.ViewportPreset)
            view.VisualStyleMode = view.ShowMaterialOption = rt.Name('Realistic')
            view.LightOption = rt.Name('SceneLight')
            view.ShowEdgedFacesEnabled = False
            view.ReflectionEnabled = view.ShadowsEnabled = view.UseTextureEnabled = True
            view.ShowHighlightEnabled = view.ProgressiveRenderingEnabled = True
            view.UseSimplifiedSkyLight = False
            view.AmbientOcclusionEnabled = False  # The scenario supplies material occlusion.
            view.ProgressiveFadingFactor = 0
            view.UseEnvironmentBackgroundColorEnabled = True
            rt.backgroundColor = rt.Color(0, 0, 0)
            rt.viewport.EnableSolidBackgroundColorMode(not skybox)
            rt.viewport.DispBkgImage = skybox
            self.report['nitrous'] = dict(
                basePreset=base_preset, preset=str(view.ViewportPreset), shadingLevel=int(view.ShadedRenderMode),
                style=str(view.VisualStyleMode), light=str(view.LightOption),
                skyMode=int(self.sky.sky_mode), skyMap=str(rt.environmentMap),
                reflection=bool(view.ReflectionEnabled), highlights=bool(view.ShowHighlightEnabled),
                simplifiedSkylight=bool(view.UseSimplifiedSkyLight),
                progressive=bool(view.ProgressiveRenderingEnabled), ambientOcclusion=bool(view.AmbientOcclusionEnabled))
        elif self.plate == 'beauty':
            if self.sky is not None:
                rt.delete(self.sky)
                self.sky = None
            # A fresh single-viewport layout can inherit wireframe. MAXtoA can
            # report a started session while Nitrous still displays wireframe.
            view = rt.NitrousGraphicsManager.GetActiveViewportSetting()
            view.VisualStyleMode = rt.Name('Realistic')
            view.ShowEdgedFacesEnabled = False
            if str(view.VisualStyleMode).lower() != 'realistic':
                raise RuntimeError('Arnold viewport requires a shaded viewport')
            ops = rt.MAXtoAViewportOps
            ops.device = rt.Name('gpu')
            ops.resolutionDivisor, ops.maxUpscale, ops.interactivity = 1, 1, 0
            if not ops.on():
                raise RuntimeError('Arnold Accelerated Viewport failed to start')
            self.report['arnold'] = dict(started=True, device=str(ops.device), divisor=ops.resolutionDivisor,
                                        upscale=ops.maxUpscale, interactivity=ops.interactivity)
        rt.forceCompleteRedraw()
        self.started = time.monotonic()
        self.last = None
        self.stable = 0
        self.later(self.capture, 4000 if self.mode == '3ds-max-nitrous' else 12000)

    def capture(self):
        if rt.viewport.getCamera() != self.cam:
            raise RuntimeError('The active camera changed during capture')
        bitmap = rt.gw.getViewportDib(captureAlpha=True)
        path = self.work / f'{self.mode}-{self.plate}.png'
        try:
            if (bitmap.width, bitmap.height) != self.native:
                raise RuntimeError('The viewport dimensions changed during capture')
            rt.pngio.setType(rt.Name('true24'))
            rt.pngio.setAlpha(True)
            bitmap.filename = str(path)
            if not rt.save(bitmap):
                raise OSError(f'Could not write {path}')
        finally:
            rt.close(bitmap)
        im = QtGui.QImage(str(path))
        small = im.scaled(96, 96, QtCore.Qt.AspectRatioMode.IgnoreAspectRatio,
                          QtCore.Qt.TransformationMode.SmoothTransformation)
        rgba = small.convertToFormat(QtGui.QImage.Format.Format_RGBA8888)
        sample = bytes(rgba.constBits())
        if self.last is not None:
            delta = sum(abs(a-b) for a,b in zip(sample, self.last)) / len(sample)
            self.stable = self.stable + 1 if delta < 0.15 else 0
        self.last = sample
        if self.stable < 2:
            if time.monotonic() - self.started > 180:
                raise TimeoutError('The viewport did not settle')
            return self.later(self.capture, 2200)
        self.report['captures'][path.name] = round(time.monotonic() - self.started, 2)
        self.begin()

    def finish(self, error=None):
        if 'arnold' in self.report:
            self.report['arnold']['stopped'] = bool(rt.MAXtoAViewportOps.off())
            if not self.report['arnold']['stopped'] and not error:
                error = 'Arnold viewport was no longer active'
        if hasattr(self, 'arnold_settings'):
            ops = rt.MAXtoAViewportOps
            ops.device, ops.resolutionDivisor, ops.maxUpscale, ops.interactivity = self.arnold_settings
            rt.pngio.setType(self.png_settings[0])
            rt.pngio.setAlpha(self.png_settings[1])
            self.main.setMinimumSize(self.window_minimum)
            self.main.restoreGeometry(self.window_geometry)
        if error:
            self.report['error'] = error
        (self.work/'finished.json').write_text(json.dumps(self.report, indent=2))
        self.timer.stop()
        if self.quit_after:
            QtCore.QTimer.singleShot(100, lambda: rt.quitMax(rt.Name('noPrompt')))


if __name__ == '__main__':
    import builtins
    builtins.fidelity_capture = Capture(os.environ['GLTF_FIDELITY_MAX_JOB'])
