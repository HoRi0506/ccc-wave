import * as esbuild from 'esbuild';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const outHtml = path.resolve(__dirname, '../server/dashboard.html');

const bundled = await esbuild.build({
  entryPoints: [path.join(__dirname, 'src/main.ts')],
  bundle: true,
  format: 'iife',
  minify: true,
  write: false,
  target: ['es2022'],
});

const jsCode = bundled.outputFiles[0].text.replace(/<\/script>/gi, '<\\/script>');
const cssCode = fs.readFileSync(path.join(__dirname, 'src/style.css'), 'utf8');

const html = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>CCC Wave Dashboard</title>
  <style>${cssCode}</style>
</head>
<body>
  <div id="root"></div>
  <script>${jsCode}</script>
</body>
</html>
`;

fs.writeFileSync(outHtml, html, 'utf8');
console.log(`Built ${outHtml} (${Buffer.byteLength(html, 'utf8')} bytes)`);
