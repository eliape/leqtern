import { createReadStream, readdirSync, readFileSync, statSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, join } from 'node:path'
import { svelte } from '@sveltejs/vite-plugin-svelte'
import { svelteTesting } from '@testing-library/svelte/vite'
import { build, type Plugin } from 'vite'
import { defineConfig } from 'vitest/config'

// PDF.js fetches these at runtime by directory URL: wasm image decoders
// (JPEG 2000 and JBIG2, common in scanned books), fonts PDFs reference but
// don't embed, CMaps for CJK text, and ICC colour profiles.
const PDFJS_ASSET_DIRS = ['wasm', 'standard_fonts', 'cmaps', 'iccs']
const pdfjsRoot = dirname(createRequire(import.meta.url).resolve('pdfjs-dist/package.json'))

/** Serve (dev) and copy (build) PDF.js's runtime assets under /pdfjs/<dir>/. */
function pdfjsAssets(): Plugin {
  return {
    name: 'pdfjs-assets',
    configureServer(server) {
      server.middlewares.use('/pdfjs', (req, res, next) => {
        const [dir, file, ...rest] = (req.url ?? '').split('?')[0].split('/').filter(Boolean)
        if (!PDFJS_ASSET_DIRS.includes(dir) || !file || rest.length || file.startsWith('.')) return next()
        const path = join(pdfjsRoot, dir, file)
        if (!statSync(path, { throwIfNoEntry: false })?.isFile()) return next()
        if (file.endsWith('.wasm')) res.setHeader('Content-Type', 'application/wasm')
        createReadStream(path).pipe(res)
      })
    },
    generateBundle() {
      for (const dir of PDFJS_ASSET_DIRS) {
        for (const file of readdirSync(join(pdfjsRoot, dir))) {
          this.emitFile({ type: 'asset', fileName: `pdfjs/${dir}/${file}`, source: readFileSync(join(pdfjsRoot, dir, file)) })
        }
      }
    },
  }
}

// The chat bot's visuals run in sealed frames that can't load modules from the app, so their
// library (src/visual/runtime.ts) is bundled into one plain script, served with KaTeX's styles
// and fonts under /visual/.
const visualDir = join(import.meta.dirname, 'src/visual')
const katexDist = join(dirname(createRequire(import.meta.url).resolve('katex/package.json')), 'dist')

async function bundleRuntime(): Promise<string> {
  const result = await build({
    configFile: false,
    logLevel: 'silent',
    build: {
      write: false,
      minify: true,
      lib: { entry: join(visualDir, 'runtime.ts'), formats: ['iife'], name: 'leqRuntime', fileName: () => 'runtime.js' },
    },
  })
  const outputs = (Array.isArray(result) ? result : [result]).flatMap((r) => ('output' in r ? r.output : []))
  const chunk = outputs.find((o) => o.type === 'chunk')
  if (!chunk || chunk.type !== 'chunk') throw new Error('The visual runtime did not build.')
  return chunk.code
}

function katexFiles(): string[] {
  return ['katex.min.css', ...readdirSync(join(katexDist, 'fonts')).filter((f) => f.endsWith('.woff2')).map((f) => `fonts/${f}`)]
}

function visualAssets(): Plugin {
  let built: { at: number; code: Promise<string> } | undefined
  const changed = () => Math.max(...readdirSync(visualDir).map((f) => statSync(join(visualDir, f)).mtimeMs))
  return {
    name: 'visual-assets',
    configureServer(server) {
      server.middlewares.use('/visual', (req, res, next) => {
        const path = (req.url ?? '').split('?')[0].replace(/^\//, '')
        res.setHeader('Access-Control-Allow-Origin', '*')
        if (path === 'runtime.js') {
          const at = changed()
          if (!built || built.at !== at) built = { at, code: bundleRuntime() }
          built.code.then(
            (code) => {
              res.setHeader('Content-Type', 'text/javascript')
              res.end(code)
            },
            (error) => next(error),
          )
          return
        }
        if (!path.startsWith('katex/') || !katexFiles().includes(path.slice(6))) return next()
        const file = join(katexDist, path.slice(6))
        res.setHeader('Content-Type', file.endsWith('.css') ? 'text/css' : 'font/woff2')
        createReadStream(file).pipe(res)
      })
    },
    async generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'visual/runtime.js', source: await bundleRuntime() })
      for (const file of katexFiles()) {
        this.emitFile({ type: 'asset', fileName: `visual/katex/${file}`, source: readFileSync(join(katexDist, file)) })
      }
    },
  }
}

// https://vite.dev/config/
export default defineConfig({
  plugins: [svelte(), svelteTesting(), pdfjsAssets(), visualAssets()],
  server: {
    // Forward API calls to the local Python backend (see ../backend).
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test-setup.ts'],
  },
})
