#!/usr/bin/env node
'use strict';
const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const usage = 'node freeze_ui.js --input <video.mp4|directory> --output <existing-directory> --mode <balanced|both|pause|spinner> [--duration 10] [--ffmpeg path] [--ffprobe path] [--jobs 4] [--dry-run] [--skip-existing]';
function options(argv) {
  const o = { duration: 10, jobs: 4, mode: 'balanced', ffmpeg: 'ffmpeg', ffprobe: 'ffprobe', dryRun: false, skipExisting: false };
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    if (k === '--help') { console.log(usage); process.exit(0); }
    if (k === '--dry-run') { o.dryRun = true; continue; }
    if (k === '--skip-existing') { o.skipExisting = true; continue; }
    const names = { '--input': 'input', '--output': 'output', '--mode': 'mode', '--duration': 'duration', '--jobs': 'jobs', '--ffmpeg': 'ffmpeg', '--ffprobe': 'ffprobe' };
    if (!names[k] || i + 1 >= argv.length) throw new Error(`Invalid or incomplete argument: ${k}\n${usage}`);
    o[names[k]] = argv[++i];
  }
  if (!o.input || !o.output) throw new Error(`Input and output are required.\n${usage}`);
  if (!['balanced', 'both', 'pause', 'spinner'].includes(o.mode)) throw new Error('Invalid --mode');
  o.duration = Number(o.duration); o.jobs = Number(o.jobs);
  if (!Number.isFinite(o.duration) || o.duration <= 0 || o.duration > 3600) throw new Error('Duration must be > 0 and <= 3600 seconds');
  if (!Number.isInteger(o.jobs) || o.jobs < 1 || o.jobs > 16) throw new Error('Jobs must be an integer between 1 and 16');
  o.input = path.resolve(o.input); o.output = path.resolve(o.output);
  if (!fs.existsSync(o.input)) throw new Error(`Input not found: ${o.input}`);
  if (!fs.existsSync(o.output) || !fs.statSync(o.output).isDirectory()) throw new Error(`Create the output directory first: ${o.output}`);
  return o;
}
function exec(program, args) {
  return new Promise((resolve, reject) => {
    let stdout = '', stderr = '';
    const p = spawn(program, args, { windowsHide: true });
    p.stdout.on('data', d => stdout += d.toString());
    p.stderr.on('data', d => stderr += d.toString());
    p.on('error', reject);
    p.on('close', code => code === 0 ? resolve(stdout) : reject(new Error(`${program} returned ${code}: ${stderr.slice(-1200)}`)));
  });
}
async function probe(program, file) {
  return JSON.parse(await exec(program, ['-v', 'error', '-show_entries', 'format=duration:stream=codec_type,duration,width,height,nb_frames', '-of', 'json', file]));
}
function inputs(o) {
  if (fs.statSync(o.input).isFile()) {
    if (path.extname(o.input).toLowerCase() !== '.mp4') throw new Error('Input file must be MP4');
    return [o.input];
  }
  return fs.readdirSync(o.input, { withFileTypes: true })
    .filter(d => d.isFile() && path.extname(d.name).toLowerCase() === '.mp4')
    .map(d => path.join(o.input, d.name)).sort((a, b) => path.basename(a).localeCompare(path.basename(b), 'en'));
}
function assign(files, mode) {
  if (mode === 'both') return files.flatMap(file => ['pause', 'spinner'].map(style => ({ file, style })));
  if (mode !== 'balanced') return files.map(file => ({ file, style: mode }));
  if (files.length % 2 !== 0) throw new Error(`Balanced assignment requires an even number of source clips; found ${files.length}`);
  const groups = new Map();
  for (const file of files) {
    const m = /^FA_(\d{3})_(\d{2})_/i.exec(path.basename(file));
    const group = m ? m[1] : '__generic__';
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push({ file, clipNumber: m ? Number(m[2]) : null });
  }
  let pause = 0, spinner = 0;
  const byFile = new Map();
  for (const group of groups.values()) {
    group.sort((a, b) => a.clipNumber !== null && b.clipNumber !== null ? a.clipNumber - b.clipNumber : path.basename(a.file).localeCompare(path.basename(b.file), 'en'));
    const first = pause <= spinner ? 'pause' : 'spinner';
    group.forEach((item, i) => {
      const style = i % 2 ? (first === 'pause' ? 'spinner' : 'pause') : first;
      byFile.set(item.file, style);
      if (style === 'pause') pause++; else spinner++;
    });
  }
  if (pause !== spinner) throw new Error(`Cannot distribute evenly: pause=${pause}, spinner=${spinner}`);
  return files.map(file => ({ file, style: byFile.get(file) }));
}
function filter(style, start, target, hasAudio) {
  const t = start.toFixed(6), d = target.toFixed(6);
  const fade = Math.max(0, start - .04).toFixed(6);
  const icon = style === 'spinner'
    ? '[1:v]fps=30,format=rgba,rotate=a=2*PI*1.15*t:ow=132:oh=132:c=none[icon]'
    : '[1:v]fps=30,format=rgba[icon]';
  const audio = hasAudio
    ? `[0:a:0]atrim=duration=${t},afade=t=out:st=${fade}:d=0.04,apad=pad_dur=${d},atrim=duration=${d}[a]`
    : `anullsrc=r=44100:cl=stereo,atrim=duration=${d}[a]`;
  return `[0:v:0]fps=30,tpad=stop_mode=clone:stop_duration=${d},trim=duration=${d},drawbox=x=0:y=0:w=iw:h=ih:color=black@0.25:t=fill:enable=gte(t\\,${t})[bg];${icon};[bg][icon]overlay=(W-w)/2:(H-h)/2:enable=gte(t\\,${t}):format=auto,format=yuv420p[v];${audio}`;
}
function outputPath(o, task) {
  const tag = Number.isInteger(o.duration) ? o.duration.toString() : String(o.duration).replace('.', 'p');
  return path.join(o.output, `${path.parse(task.file).name}_${tag}s_${task.style}.mp4`);
}
async function verify(o, file, width, height) {
  const info = await probe(o.ffprobe, file);
  const video = info.streams.find(s => s.codec_type === 'video');
  const audio = info.streams.find(s => s.codec_type === 'audio');
  const expectedFrames = Math.round(o.duration * 30);
  if (!video || !audio || Number(video.width) !== width || Number(video.height) !== height ||
      Math.abs(Number(info.format.duration) - o.duration) > 0.05 || Number(video.nb_frames) !== expectedFrames) {
    throw new Error(`Output verification failed: ${file} ${JSON.stringify(info)}`);
  }
}
async function main() {
  const o = options(process.argv.slice(2));
  const files = inputs(o);
  if (!files.length) throw new Error('No MP4 files directly inside input');
  const jobs = assign(files, o.mode).map(t => ({ ...t, output: outputPath(o, t) }));
  for (const t of jobs) if (path.resolve(t.file).toLowerCase() === path.resolve(t.output).toLowerCase()) throw new Error('Output would overwrite its input');
  const styles = { pause: jobs.filter(t => t.style === 'pause').length, spinner: jobs.filter(t => t.style === 'spinner').length };
  console.log(`Plan: sources=${files.length}, outputs=${jobs.length}, pause=${styles.pause}, spinner=${styles.spinner}, duration=${o.duration}s, output=${o.output}`);
  if (o.dryRun) { jobs.forEach(t => console.log(`${path.basename(t.file)} -> ${path.basename(t.output)}`)); return; }
  if (!o.skipExisting && jobs.some(t => fs.existsSync(t.output))) throw new Error('Some output files already exist. Refusing to overwrite. Use a fresh directory or --skip-existing after verifying results.');
  const assets = path.resolve(__dirname, '..', 'assets');
  for (const style of ['pause', 'spinner']) if (!fs.existsSync(path.join(assets, `ui_${style}.png`))) throw new Error(`Missing bundled ${style} icon`);
  let next = 0, completed = 0, skipped = 0; const errors = [];
  async function worker() {
    while (next < jobs.length) {
      const t = jobs[next++];
      try {
        const source = await probe(o.ffprobe, t.file);
        const v = source.streams.find(s => s.codec_type === 'video');
        const duration = Number(v?.duration || source.format.duration);
        if (!v || !v.width || !v.height || !(duration > 0 && duration < o.duration)) throw new Error(`Unsupported length or video stream; duration=${duration}, requested=${o.duration}. Existing longer video will not be trimmed.`);
        if (fs.existsSync(t.output)) {
          if (!o.skipExisting) throw new Error('Output exists');
          await verify(o, t.output, v.width, v.height); skipped++; continue;
        }
        const hasAudio = source.streams.some(s => s.codec_type === 'audio');
        await exec(o.ffmpeg, ['-n', '-hide_banner', '-loglevel', 'error', '-i', t.file, '-loop', '1', '-i', path.join(assets, `ui_${t.style}.png`),
          '-filter_complex', filter(t.style, duration, o.duration, hasAudio), '-map', '[v]', '-map', '[a]', '-t', String(o.duration),
          '-r', '30', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '18', '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', t.output]);
        await verify(o, t.output, v.width, v.height);
        completed++;
        if (completed % 20 === 0 || completed === jobs.length) console.log(`Rendered ${completed}/${jobs.length}`);
      } catch (err) { errors.push(`${path.basename(t.file)} [${t.style}]: ${err.message}`); console.error(`FAILED ${errors[errors.length - 1]}`); }
    }
  }
  await Promise.all(Array.from({ length: Math.min(o.jobs, jobs.length) }, worker));
  console.log(`Results: rendered=${completed}, verified-existing=${skipped}, failed=${errors.length}, total=${jobs.length}`);
  if (errors.length) process.exitCode = 1;
}
main().catch(err => { console.error(err.message); process.exitCode = 1; });
