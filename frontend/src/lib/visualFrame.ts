/**
 * The page a chat visual runs in: the model's code, its data and the app's colours, in a frame
 * sandboxed to scripts only (no same-origin access to the app, no forms, popups or top-level
 * navigation) whose content security policy lets it load nothing but the visual library and
 * KaTeX's styles from the app, and connect nowhere.
 */

/** A visual as the backend keeps it. */
export type VisualSpec = { title: string; code: string; data?: unknown }

/** The app's colours and font, which the visual library styles everything from. */
export type VisualTheme = { dark: boolean; text: string; muted: string; border: string; surface: string; background: string; accent: string; danger: string; font: string }

/** The theme the app shows now, read from its CSS. */
export function currentTheme(root: HTMLElement = document.documentElement): VisualTheme {
  const css = getComputedStyle(root)
  const token = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback
  const dark = root.dataset.theme === 'dark' || (root.dataset.theme !== 'light' && matchMedia?.('(prefers-color-scheme: dark)').matches)
  return {
    dark: !!dark,
    text: css.color || (dark ? '#e6edf3' : '#1f2328'),
    muted: token('--muted', '#59636e'),
    border: token('--border', '#d0d7de'),
    surface: token('--surface', '#ffffff'),
    background: token('--chat-bg', '#f6f8fa'),
    accent: token('--accent', '#0969da'),
    danger: token('--danger', '#cf222e'),
    font: css.fontFamily || 'system-ui, sans-serif',
  }
}

/** JSON that is safe inside a <script> element. */
function scriptJson(value: unknown): string {
  return JSON.stringify(value ?? null).replace(/</g, '\\u003c').replace(/\u2028/g, '\\u2028').replace(/\u2029/g, '\\u2029')
}

/** The frame's whole document, for its srcdoc. `origin` is the app's, where the library is served. */
export function visualDocument(visual: VisualSpec, theme: VisualTheme, origin: string = location.origin): string {
  const policy = [
    "default-src 'none'",
    `script-src 'unsafe-inline' ${origin}/visual/runtime.js`,
    `style-src 'unsafe-inline' ${origin}/visual/katex/`,
    `font-src ${origin}/visual/katex/`,
    'img-src data: blob:',
    "connect-src 'none'",
    "form-action 'none'",
    "base-uri 'none'",
  ].join('; ')
  // The code goes in a function, so a stray `</script` in it can't end the script element.
  const code = visual.code.replace(/<\/(script)/gi, '<\\/$1').replace(/<!--/g, '<\\!--')
  return `<!doctype html>
<html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="${policy}">
<link rel="stylesheet" href="${origin}/visual/katex/katex.min.css">
<script type="application/json" id="leq-theme">${scriptJson(theme)}</script>
<script type="application/json" id="leq-data">${scriptJson(visual.data)}</script>
</head><body>
<script src="${origin}/visual/runtime.js" crossorigin="anonymous"></script>
<script>
leq.run(function (leq, Plot, THREE, data) {
"use strict";
${code}
})
</script>
</body></html>`
}
