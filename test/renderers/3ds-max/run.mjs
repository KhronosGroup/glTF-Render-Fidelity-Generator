import {spawnSync} from 'node:child_process';
import {dirname, join, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {DEVICE_PIXEL_RATIO} from '../../../lib/common.js';

const [mode, config] = process.argv.slice(2);
const {scenario, outputFile} = JSON.parse(config);
const here = dirname(fileURLToPath(import.meta.url));
const job = {
  scenario, modes: [mode], pixelRatio: DEVICE_PIXEL_RATIO,
  model: resolve(here, scenario.model), lighting: resolve(here, scenario.lighting),
  output: dirname(resolve(outputFile)),
  outputFile: resolve(outputFile)
};

const result = spawnSync(process.env.PYTHON || 'python', [join(here, 'render.py'), JSON.stringify(job)],
                         {stdio: 'inherit'});
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
