"""Launch an isolated interactive 3ds Max, then package its native camera pixels."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

import numpy as np
from PIL import Image
from material_inputs import prepare_materials


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def stage_display(work):
    # Stephen Hill's fitted ACES curve from BakingLab. See ACES-LICENSE.txt.
    # Babylon's RRTAndODTFit is separable. The OCIO config supplies its input
    # and output matrices, its camera exposure, and the display gamma.
    knots = np.exp2(np.linspace(-10, 8, 97))
    knots[0] = 0
    fitted = ((knots * (knots + 0.0245786) - 0.000090537)
              / (knots * (0.983729 * knots + 0.4329510) + 0.238081))
    levels = [format(value, '.8g') for value in fitted]
    # A 3D cube uses red as its fastest axis. Format each of the 97 scalar
    # values once and stream blue slices to keep staging fast and bounded.
    red_green = [f'{red} {green} ' for green in levels for red in levels]
    with (work/'babylon-fit.cube').open('w', encoding='ascii', newline='\n') as lut:
        lut.write('TITLE "Babylon 6.48.1 ACES fit"\nLUT_3D_SIZE 97\n'
                  'DOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n')
        for blue in levels:
            lut.write('\n'.join(prefix + blue for prefix in red_green))
            lut.write('\n')
    source = Path(__file__).with_name('babylon.ocio')
    return str(shutil.copy2(source, work/source.name))


def stage(job, work):
    source, lighting = Path(job['model']).resolve(), Path(job['lighting'])
    if source.suffix.lower() == '.glb':
        with source.open('rb') as stream:
            header = stream.read(20)
            if header[:4] != b'glTF' or header[16:20] != b'JSON':
                raise ValueError('Expected a binary glTF 2.0 asset')
            manifest = json.loads(stream.read(int.from_bytes(header[12:16], 'little')))
    else:
        manifest = json.loads(source.read_text(encoding='utf-8-sig'))
    # Max can extract textures alongside an input asset. Recreate only its relative
    # dependency tree inside the job, including ../ references and hybrid GLBs.
    files = {source}
    for resource in manifest.get('images', []) + manifest.get('buffers', []):
        uri = resource.get('uri', '')
        if not uri or uri.startswith('data:'):
            continue
        url = urlsplit(uri)
        relative = Path(unquote(url.path))
        if url.scheme or url.netloc or relative.is_absolute():
            raise ValueError(f'Expected a file relative to the model: {uri}')
        files.add((source.parent/relative).resolve())
    base = Path(os.path.commonpath([f.parent for f in files]))
    for f in files:
        target = work/'model'/f.relative_to(base)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
    model = work/'model'/source.relative_to(base)
    if '3ds-max-arnold-accelerated' in job['modes'] and not job['scenario']['renderSkybox']:
        for material in manifest.get('materials', []):
            extensions = material.get('extensions', {})
            if (material.get('alphaMode', 'OPAQUE') == 'BLEND'
                    or any(k in extensions for k in ('KHR_materials_transmission', 'KHR_materials_diffuse_transmission'))):
                raise ValueError('Arnold background differencing has only been validated for opaque coverage.')
    return dict(job, model=str(model), driverDirectory=str(Path(__file__).resolve().parent),
                materials=prepare_materials(model, manifest, work),
                ocioConfig=stage_display(work),
                lighting=str(shutil.copy2(lighting, work/lighting.name)))


def read_plate(path, crop):
    with Image.open(path) as image:
        return np.asarray(image.convert('RGBA').crop(crop)).copy()


def package(job, work, report):
    size = report['outputSize']
    x, y = ((v - w)//2 for v, w in zip(report['framebuffer'], size))
    crop = (x, y, x + size[0], y + size[1])
    report.update(scenario=job['scenario'], modelSha256=sha256(Path(job['model'])),
                  environmentSha256=sha256(Path(job['lighting'])), crop=list(crop))
    outputs = []
    for mode in job['modes']:
        beauty = read_plate(work/f'{mode}-beauty.png', crop)
        if job['scenario']['renderSkybox']:
            beauty[:, :, 3] = 255
        elif mode == '3ds-max-arnold-accelerated':
            # The viewport delivers its beauty against an opaque display surface. Use
            # a second camera-only plate with the same HDR lighting to measure coverage.
            light = read_plate(work/f'{mode}-white.png', crop)
            difference = np.median(light[:, :, :3].astype('float32') - beauty[:, :, :3], axis=2)
            # The most common strong neutral difference represents an uncovered pixel;
            # its range depends on the active Max display/view transform.
            clear = difference[difference > 64].astype('uint8')
            if len(clear) < 16:
                raise ValueError('No uncovered calibration area for Arnold alpha')
            white = int(np.bincount(clear).argmax())
            alpha = np.clip(1 - difference/white, 0, 1)
            # Sub-code-value differences across converged samples are rounding noise.
            alpha[difference <= 2] = 1
            alpha[difference >= white-1] = 0
            beauty[:, :, :3] = np.clip(beauty[:, :, :3]/np.maximum(alpha[:, :, None], 1/255),
                                       0, 255).round().astype('uint8')
            beauty[:, :, 3] = (alpha*255).round().astype('uint8')
            report['arnold']['alphaWhitePlateLevel'] = white
        if not np.any(beauty[:, :, 3]) or not np.ptp(beauty[:, :, :3]):
            raise ValueError(f'{mode} produced a blank frame')
        beauty[beauty[:, :, 3] == 0, :3] = 0
        image = Image.fromarray(beauty)
        golden = work/f'{mode}-golden.webp'
        image.save(golden, format='WEBP', lossless=True, exact=True, method=6)
        report.setdefault('outputs', {})[golden.name] = dict(sha256=sha256(golden), bounds=image.getbbox())
        outputs.append(golden)
    for mode in job['modes']:
        receipt = work/f'{mode}-capture.json'
        result = {k:v for k,v in report.items() if k not in ('nitrous','arnold','captures','outputs')}
        result.update(mode=mode, settings=report['nitrous' if mode == '3ds-max-nitrous' else 'arnold'],
                      settledSeconds={k:v for k,v in report['captures'].items() if k.startswith(mode+'-')},
                      image=report['outputs'][mode+'-golden.webp'])
        receipt.write_text(json.dumps(result, indent=2) + '\n')
        outputs.append(receipt)
    output = Path(job['output'])
    output.mkdir(parents=True, exist_ok=True)
    for path in outputs:
        # Publish only after all requested plates have passed verification.
        with tempfile.NamedTemporaryFile(dir=output, delete=False) as staged:
            with path.open('rb') as stream:
                shutil.copyfileobj(stream, staged)
        destination = Path(job['outputFile']) if path.suffix == '.webp' else output/path.name
        os.replace(staged.name, destination)
    return report


def main(job):
    if sys.platform != 'win32':
        raise RuntimeError('3ds Max viewport capture requires a Windows desktop session.')
    default = Path(os.environ['ProgramFiles'])/'Autodesk/3ds Max 2027/3dsmax.exe'
    exe = Path(os.environ.get('MAX_EXE', default))
    if not exe.is_file():
        raise FileNotFoundError(f'Set MAX_EXE to the 3dsmax.exe to capture. Tried {exe}')
    with tempfile.TemporaryDirectory(prefix='gltf-max-') as name:
        work = Path(name)
        jobfile = work/'job.json'
        jobfile.write_text(json.dumps(stage(job, work)))
        worker = Path(__file__).with_name('viewport.py').resolve()
        env = dict(os.environ, GLTF_FIDELITY_MAX_JOB=str(work))
        process = subprocess.Popen([str(exe), '-q', '-silent', '-u', 'PythonHost', str(worker)], env=env)
        try:
            process.wait(timeout=900)
        except (KeyboardInterrupt, subprocess.TimeoutExpired):
            process.kill()
            process.wait()
            raise
        finished = work/'finished.json'
        if not finished.is_file():
            raise RuntimeError(f'3ds Max exited ({process.returncode}) without a capture report.')
        report = json.loads(finished.read_text())
        if report.get('error'):
            raise RuntimeError(report['error'])
        package(job, work, report)
        print(f"Saved {', '.join(job['modes'])} for {job['scenario']['name']} in {job['output']}")


if __name__ == '__main__':
    main(json.loads(sys.argv[1]))
