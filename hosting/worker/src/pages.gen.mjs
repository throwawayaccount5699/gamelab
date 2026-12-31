// Generated from webui/src/gate/ by `scripts/webui_build.py --gate`. Do not edit.
export const STYLE = `/* The gate's own small sheet. The values are those of DESIGN.md, section 9. From the site it takes three open files, the fonts and the dusk drawn for
   it; without them the colours and the system's font stand. */
@font-face { font-family: "Wix Madefor Display"; src: url(/static/wix-madefor-display.woff2) format("woff2"); font-weight: 400 800; font-display: swap; }
@font-face { font-family: "Wix Madefor Text"; src: url(/static/wix-madefor-text.woff2) format("woff2"); font-weight: 400 800; font-display: swap; }
:root {
  color-scheme: dark;
  --color-background-surface: #24173a;
  --color-background-muted: #33234a;
  --color-text-primary: #f9f4ee;
  --color-text-secondary: #c9bdd6;
  --color-text-disabled: #84769a;
  --color-accent: #aab0f8;
  --color-accent-hover: #c3c8ff;
  --color-on-accent: #17132c;
  --color-border: #3a2c4d;
  --color-border-control: #8d7ea5;
  --color-error: #ffa3a8;
}
* { box-sizing: border-box; }
[hidden] { display: none; }
html, body { overflow-x: clip; }
body {
  margin: 0; min-height: 100vh; min-height: 100dvh; padding: clamp(24px, 13vh, 136px) 16px 280px; color: var(--color-text-primary);
  font: 1rem/1.5 "Wix Madefor Text", system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  background: #1d1238 url(/static/dusk.svg) 62% 100% / max(100%, 1300px) auto no-repeat;  /* the drawing's own sky goes on above it */
}
main { max-width: 26rem; margin: 0 auto; padding: 24px; background: rgb(46 26 62 / .84); border-radius: 18px; -webkit-backdrop-filter: blur(16px); backdrop-filter: blur(16px);
  box-shadow: inset 0 1px 0 rgb(255 212 184 / .42), inset 0 0 0 1px rgb(255 255 255 / .07), 0 32px 56px -32px rgb(9 4 16 / .8); }
main > :last-child { margin-bottom: 0; }
@media (width >= 640px) { main { padding: 32px; } }
h1, h2 { font-family: "Wix Madefor Display", system-ui, sans-serif; font-weight: 500; letter-spacing: -.022em; }
h1 { margin: 0 0 16px; font-size: 2.25rem; line-height: 1.1; }
h2 { margin: 32px 0 8px; padding-top: 24px; border-top: 1px solid var(--color-border); font-size: 1.375rem; line-height: 1.25; }
p { margin: 0 0 16px; }
a { color: inherit; text-underline-offset: 3px; }
a.row { display: inline-flex; align-items: center; min-height: 44px; }
code { font: 0.875rem/1.5 ui-monospace, "SF Mono", Menlo, Consolas, monospace; overflow-wrap: anywhere; }
label { display: block; margin-bottom: 4px; font-weight: 600; }
input, button { display: block; width: 100%; min-height: 44px; border-radius: 10px; font: inherit; }
input { margin-bottom: 16px; padding: 8px 12px; color: inherit; background: var(--color-background-surface); border: 1px solid var(--color-border-control); }
input[aria-invalid="true"] { border-color: var(--color-error); }
button {
  padding: 8px 16px; color: var(--color-on-accent); background: var(--color-accent); border: 1px solid var(--color-accent);
  border-radius: 99px; font-weight: 600; cursor: pointer; transition: background-color 125ms;
}
button:hover { background: var(--color-accent-hover); }
button:active { background: var(--color-text-secondary); }
button.quiet { color: var(--color-text-primary); background: none; border-color: var(--color-border-control); }
button.quiet:hover { background: var(--color-background-muted); }
button:disabled { color: var(--color-text-disabled); background: var(--color-background-muted); border-color: var(--color-background-muted); cursor: default; }
:focus-visible { outline: 2px solid var(--color-accent-hover); outline-offset: 2px; }
#note, #error { margin: 16px 0; }
#note:empty { margin: 0; }
#error:empty { margin: 8px 0; }
#note { color: var(--color-text-secondary); }
#error { color: var(--color-error); }
.end { margin-top: 32px; padding-top: 24px; border-top: 1px solid var(--color-border); }
@media (prefers-reduced-motion: reduce) { button { transition: none; } }
`
export const SIGN_IN = `<!DOCTYPE html>
<html lang="en"><head><meta charSet="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/><title>Sign in - Stage browser</title><link rel="stylesheet" href="/auth/sign.css"/><script src="/auth/sign.js" defer=""></script></head><body><main><h1>Sign in</h1><p>This page is private or does not exist.</p><button id="login" type="button" disabled="">Sign in with a passkey</button><p id="note" role="status">The buttons on this page need its script, which has not run. Turn on JavaScript or load the page again.</p><p id="error" role="alert"></p><p><a class="row" href="/auth/register">New device? Enter a code</a></p><p class="end">Open to everyone: <a href="/lore">Lore</a> and <a href="/glossary">Glossary</a>.</p><p>Access is by invitation.</p></main></body></html>
`
export const REGISTER = `<!DOCTYPE html>
<html lang="en"><head><meta charSet="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/><title>Add this device - Stage browser</title><link rel="stylesheet" href="/auth/sign.css"/><script src="/auth/sign.js" defer=""></script></head><body><main><h1>Add this device</h1><form id="register"><p id="help">The code comes from the computer that publishes this site. It lasts 10 minutes and works once.</p><label for="code">Code</label><input id="code" autoComplete="off" autoCapitalize="characters" spellCheck="false" maxLength="32" required="" autofocus="" aria-describedby="help error" name="code"/><button disabled="">Register this device</button></form><p id="note" role="status">The buttons on this page need its script, which has not run. Turn on JavaScript or load the page again.</p><p id="error" role="alert"></p><div id="done" hidden=""><button id="login" type="button" disabled="">Sign in now</button><p><a class="row" href="/auth/register">Enter another code</a></p></div><p class="end"><button id="logout" class="quiet" type="button" disabled="">Sign out on this device</button></p></main></body></html>
`
export const DEVICE = `<!DOCTYPE html>
<html lang="en"><head><meta charSet="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/><title>This device - Stage browser</title><link rel="stylesheet" href="/auth/sign.css"/><script src="/auth/sign.js" defer=""></script></head><body><main><h1>This device</h1><div id="signed"><p><a class="row" href="/">Back to Home</a></p><p>This device is signed in. A sign-in lasts at most 30 days.</p><button id="logout" type="button" disabled="">Sign out</button></div><p id="note" role="status">The buttons on this page need its script, which has not run. Turn on JavaScript or load the page again.</p><p id="error" role="alert"></p><div id="done" hidden=""><p><a class="row" href="/">Sign in</a></p><p><a class="row" href="/lore">Lore</a></p></div><h2>Add or remove a device</h2><p>To add one, open this site on it and choose &quot;New device? Enter a code&quot;. The computer that publishes this site makes the code, with <code>tools.web gate invite</code>.</p><p>To remove one, use <code>tools.web gate list</code> and <code>gate remove</code> on that computer. It is signed out within a minute.</p></main></body></html>
`
export const TROUBLE = `<!DOCTYPE html>
<html lang="en"><head><meta charSet="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/><title>The site is not answering - Stage browser</title><link rel="stylesheet" href="/auth/sign.css"/></head><body><main><h1>The site is not answering</h1><p>This page could not be loaded. Load it again in a minute.</p><p><a class="row" href="/">Go to the start page</a></p></main></body></html>
`
